"""Multi-agent coordination on the graph: work leases, collision checks, a no-overlap planner, verdict conflicts.

A Lease says "agent A is doing <kind> on node N until T". Collisions are found through the graph, not by name: two leases collide when
their targets are the same node or are linked by RESTS_ON / USES within HOPS steps in either direction (editing a provision while
another agent re-verifies its dependents is a collision even though the ids differ). Duplicate reviews of one node collide too.
Checks and the insert run in one transaction on a store that allows a single opener, so two agents cannot both be granted.
"""

from __future__ import annotations

import datetime as dt

from . import queries as q
from . import reason as R

HOPS = 3
KINDS = ("review", "edit", "build")
DEFAULT_TTL_MIN = 60


def _now():
    return dt.datetime.now(dt.timezone.utc)


def _iso(t):
    return t.isoformat()


def leases(conn, active_only=True, limit=200):
    rows = q.run(
        conn,
        "MATCH (l:Lease)-[:HOLDS]->(t) RETURN l.id AS id, l.agent AS agent, t.id AS target, l.kind AS kind, l.intent AS intent, l.at AS at, l.expires AS expires, l.status AS status, l.outcome AS outcome ORDER BY l.at",
        limit=limit,
    )["rows"]
    now = _iso(_now())
    for r in rows:
        if r["status"] == "active" and r["expires"] < now:
            r["status"] = "expired"
    return {"leases": [r for r in rows if r["status"] == "active"] if active_only else rows}


def _related(conn, target, other_ids):
    """Hops and relation between target and each id in other_ids, either direction, over RESTS_ON|USES."""
    if not other_ids:
        return {}
    out = {}
    for rel, cy in (
        (
            "depends-on",
            f"MATCH p = (a {{id: $t}})-[:RESTS_ON|USES*1..{HOPS}]->(b) WHERE b.id IN $o RETURN b.id AS id, min(length(p)) AS h",
        ),
        (
            "depended-on-by",
            f"MATCH p = (b)-[:RESTS_ON|USES*1..{HOPS}]->(a {{id: $t}}) WHERE b.id IN $o RETURN b.id AS id, min(length(p)) AS h",
        ),
    ):
        for r in q.run(conn, cy, {"t": target, "o": list(other_ids)}, 10**6)["rows"]:
            if r["id"] not in out or r["h"] < out[r["id"]][1]:
                out[r["id"]] = (rel, r["h"])
    # two provisions that share a dependent: editing both would touch the same decision
    for r in q.run(
        conn,
        "MATCH (a {id: $t})<-[:RESTS_ON]-(d)-[:RESTS_ON]->(b) WHERE b.id IN $o AND b.id <> $t RETURN b.id AS id, count(DISTINCT d) AS n",
        {"t": target, "o": list(other_ids)},
        10**6,
    )["rows"]:
        if r["id"] not in out:
            out[r["id"]] = ("shares-dependent", 2)
    return out


def check(conn, agent, target, kind="review"):
    """Collisions a new lease on target would have with other agents' active leases."""
    q.require(conn, target)
    act = [l for l in leases(conn)["leases"] if l["agent"] != agent]
    rel = _related(conn, target, {l["target"] for l in act})
    cols = []
    for l in act:
        if l["target"] == target:
            cols.append(
                {
                    "with": l["id"],
                    "agent": l["agent"],
                    "target": target,
                    "relation": "same-node",
                    "hops": 0,
                    "their_kind": l["kind"],
                    "blocking": True,
                }
            )
        elif l["target"] in rel:
            r, h = rel[l["target"]]
            cols.append(
                {
                    "with": l["id"],
                    "agent": l["agent"],
                    "target": l["target"],
                    "relation": r,
                    "hops": h,
                    "their_kind": l["kind"],
                    "blocking": kind != "review" or l["kind"] != "review",
                }
            )
    return cols


def claim(conn, agent, target, kind="review", intent="", ttl_min=DEFAULT_TTL_MIN):
    if kind not in KINDS:
        raise q.QueryError(
            f"kind must be one of {KINDS}",
            "review: read and judge; edit: change facts or code; build: run a build over it",
        )
    if not agent.strip():
        raise q.QueryError("agent name required", "pass a stable agent id so collisions name who holds what")
    conn.autocommit = False
    try:
        cols = check(conn, agent, target, kind)
        if any(c["blocking"] for c in cols):
            conn.rollback()
            return {
                "granted": False,
                "collisions": cols,
                "advice": "pick another target from `plan`, wait for the holder to release, or ask the holder",
            }
        now = _now()
        lid = f"lease:{now.strftime('%Y%m%dT%H%M%S%f')}"
        conn.execute(
            "MATCH (t {id: $t}) CREATE (l:Lease {id: $i, agent: $a, kind: $k, intent: $n, at: $at, expires: $ex, status: 'active', outcome: ''})-[:HOLDS]->(t)",
            {
                "t": target,
                "i": lid,
                "a": agent,
                "k": kind,
                "n": intent,
                "at": _iso(now),
                "ex": _iso(now + dt.timedelta(minutes=ttl_min)),
            },
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.autocommit = True
    return {"granted": True, "lease": lid, "expires_in_min": ttl_min, "warnings": cols}


def release(conn, lease_id, outcome="done"):
    rows = q.run(conn, "MATCH (l:Lease {id: $i}) RETURN l.status AS s, l.agent AS a", {"i": lease_id})["rows"]
    if not rows:
        raise q.QueryError(f"no such lease {lease_id}", "list active leases with `sovctx leases`")
    conn.execute("MATCH (l:Lease {id: $i}) SET l.status = 'released', l.outcome = $o", {"i": lease_id, "o": outcome})
    return {"released": lease_id, "agent": rows[0]["a"], "outcome": outcome}


def plan(conn, agents, domain=None, limit=40):
    """Split open root causes among agents so no two agents touch the same flagged node.
    Groups that share a flagged subject (a decision resting on two changed statutes) are merged into one unit of work."""
    agents = [a for a in agents if a.strip()] or ["agent-1"]
    t = R.triage(conn, domain, 10**6)
    ds = R.derive(conn, domain)
    subj = {}
    for d in ds:
        if d.get("support"):
            subj.setdefault(d["support"], set()).add(d["subject"])
    parent = {g: g for g in subj}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    owner = {}
    for g, ss in subj.items():
        for s in ss:
            if s in owner:
                parent[find(g)] = find(owner[s])
            else:
                owner[s] = g
    units = {}
    for g in t["groups"]:
        units.setdefault(find(g["root_cause"]), []).append(g)
    held = {l["target"] for l in leases(conn)["leases"]}
    work = []
    for u in units.values():
        u.sort(key=lambda g: -g["priority"])
        if any(g["root_cause"] in held for g in u):
            continue
        work.append(
            {"groups": u, "flags": sum(g["flags"] for g in u), "priority": round(sum(g["priority"] for g in u), 3)}
        )
    work.sort(key=lambda w: -w["priority"])
    load = {a: 0 for a in agents}
    assign = {a: [] for a in agents}
    for w in work[:limit]:
        a = min(load, key=lambda x: (load[x], x))
        load[a] += w["flags"]
        assign[a].append(
            {
                "order": [
                    {"step": "review root cause", "target": g["root_cause"], "action": g["action"]} for g in w["groups"]
                ],
                "flags": w["flags"],
                "priority": w["priority"],
            }
        )
    return {
        "agents": {a: {"units": v, "flags": load[a]} for a, v in assign.items()},
        "units": len(work),
        "merged_units": sum(1 for w in work if len(w["groups"]) > 1),
        "skipped_held": len(units) - len(work),
        "note": "Units are disjoint in flagged nodes; claim each root cause with `claim` before starting.",
    }


def conflicts(conn):
    """Nodes where different authors recorded different final verdicts. Disputed nodes stay on the agenda until someone adds a reason that cites new evidence."""
    by = {}
    for d in R._dispositions(conn):
        if d["verdict"] in ("confirmed", "dismissed") and not str(d["author"]).startswith("model:"):
            by.setdefault(d["target"], {})[d["author"]] = d
    out = []
    for tgt, au in by.items():
        vs = {d["verdict"] for d in au.values()}
        if len(vs) > 1:
            out.append(
                {
                    "target": tgt,
                    "verdicts": {
                        a: {"verdict": d["verdict"], "reason": d["reason"], "at": d["at"]} for a, d in au.items()
                    },
                    "resolve": "add a `needs-info` verdict naming the missing evidence, or both authors re-review against `sovctx why`",
                }
            )
    return {"disputed": len(out), "items": out}
