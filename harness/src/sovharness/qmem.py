"""Query memory and shared context for multi-agent work on one graph.

Loop: an agent answers with a program (or Cypher) -> saves it as a (:Query) with its intent, description, parameter names and the nodes
it touched -> writes what it learned as (:Finding) nodes CONCERNS graph nodes (ABOUT is taken by the health schema), in its private fork -> publishes the fork's delta to the
shared store while holding a lease on each node it wrote about. A later agent, from a blank prompt, finds saved queries by intent or
words (few-shot memory), runs one by id with new parameters (no API lookup, no program to write), reads findings on a node before
working on it, and skips nodes another agent already covered or holds.

Query cache: a Query keeps its last parameters, last result (<= 4 KB) and the facts version it ran on; same parameters on the same
facts version return the cached rows without running (`cache: hit`). Facts version = counts of fact labels plus the latest event date,
so agent writes (findings, verdicts, leases) never invalidate it.

Writes are traced as (:ToolCall) when patch6's sovctx.trace is present (same statement as the write), else plain.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from pathlib import Path

from sovctx import coord
from sovctx import fork as fk
from sovctx import queries as q
from sovctx.db import open_store

from . import codemode

LABELS = ("Query", "Finding")
for _l in LABELS:  # carry query memory in fork deltas (build thread: add to fork.WRITE_LABELS; tracked as HARNESS-1)
    if _l not in fk.WRITE_LABELS:
        fk.WRITE_LABELS.append(_l)
FACT_LABELS = ("Statute", "Opinion", "Event", "Rule", "Study", "Recommendation", "Authority", "Jurisdiction")
CACHE_BYTES = 4000


def _now():
    return dt.datetime.now(dt.timezone.utc)


def facts_version(conn) -> str:
    parts = [
        f"{lab}={q.run(conn, f'MATCH (n:{lab}) RETURN count(n) AS n', limit=1)['rows'][0]['n']}" for lab in FACT_LABELS
    ]
    parts.append(str(q.run(conn, "MATCH (e:Event) RETURN max(e.at) AS m", limit=1)["rows"][0]["m"]))
    return hashlib.sha1("|".join(parts).encode()).hexdigest()[:12]


def _ids_in(value, out=None, cap=40):
    out = out if out is not None else []
    if len(out) >= cap:
        return out
    if (
        isinstance(value, str)
        and value.split(":", 1)[0] in ("statute", "opinion", "rule", "study", "rec", "guideline", "event")
        and ":" in value
    ):
        if value not in out:
            out.append(value)
    elif isinstance(value, dict):
        for v in value.values():
            _ids_in(v, out, cap)
    elif isinstance(value, (list, tuple)):
        for v in value:
            _ids_in(v, out, cap)
    return out


def query_id(intent: str, text: str) -> str:
    return "query:" + hashlib.sha1(f"{intent}\n{text}".encode()).hexdigest()[:12]


def save_query(conn, agent, intent, description, text, params, result, kind="program"):
    """MERGE a Query by (intent, text); count uses; keep last params/result for the cache; link TOUCHED nodes that exist."""
    qid = query_id(intent, text)
    res = json.dumps(result, default=str)
    now = _now().isoformat()
    conn.execute(
        "MERGE (x:Query {id: $id}) ON CREATE SET x.intent = $intent, x.description = $d, x.kind = $k, x.text = $t, x.param_names = $pn, "
        "x.author = $a, x.at = $now, x.uses = 0 "
        "SET x.uses = x.uses + 1, x.last_agent = $a, x.last_used = $now, x.last_params = $p, x.last_result = $r, x.facts = $fv",
        {
            "id": qid,
            "intent": intent,
            "d": description,
            "k": kind,
            "t": text,
            "pn": sorted(params),
            "a": agent,
            "now": now,
            "p": json.dumps(params, sort_keys=True),
            "r": res if len(res) <= CACHE_BYTES else "",
            "fv": facts_version(conn),
        },
    )
    ids = _ids_in(result)
    if ids:
        conn.execute(
            "MATCH (x:Query {id: $q}) MATCH (n) WHERE n.id IN $ids MERGE (x)-[:TOUCHED]->(n)", {"q": qid, "ids": ids}
        )
    return {"query": qid, "touched": len(ids)}


def find_queries(conn, intent: str | None = None, text: str = "", limit: int = 5):
    """Saved queries by exact intent, else by word overlap with intent/description; most used first. Returns program text (few-shot)."""
    rows = q.run(
        conn,
        "MATCH (x:Query) RETURN x.id AS id, x.intent AS intent, x.description AS description, x.kind AS kind, x.text AS text, "
        "x.param_names AS params, x.last_params AS example_params, x.uses AS uses, x.author AS author ORDER BY x.uses DESC, x.id",
        limit=500,
    )["rows"]
    if intent:
        hits = [r for r in rows if r["intent"] == intent]
    else:
        words = {w for w in text.lower().replace("?", " ").split() if len(w) > 3}
        scored = [
            (len(words & set(f"{r['intent'].replace('_', ' ')} {r['description']}".lower().split())), r) for r in rows
        ]
        hits = [r for s, r in sorted(scored, key=lambda x: -x[0]) if s >= 2]
    return {"queries": hits[:limit], "total_saved": len(rows)}


def run_saved(db, query_id_: str, params: dict | None = None, max_rows: int = 100):
    """Run a saved query by id with new parameters. Same params on the same facts version -> cached result, nothing runs."""
    with open_store(db) as conn:
        r = q.run(
            conn,
            "MATCH (x:Query {id: $i}) RETURN x.text AS text, x.kind AS kind, x.last_params AS lp, x.last_result AS lr, x.facts AS fv, x.param_names AS pn",
            {"i": query_id_},
            1,
        )["rows"]
        if not r:
            raise q.QueryError(f"no saved query {query_id_!r}", "find one with sovctx_queries (by intent or words)")
        r = r[0]
        p = params if params is not None else json.loads(r["lp"] or "{}")
        missing = [n for n in (r["pn"] or []) if n not in p]
        if missing:
            raise q.QueryError(f"missing params {missing}", f"this query takes {r['pn']}")
        if r["lr"] and json.dumps(p, sort_keys=True) == r["lp"] and r["fv"] == facts_version(conn):
            out = json.loads(r["lr"])
            return (
                {**out, "cache": "hit", "query": query_id_}
                if isinstance(out, dict)
                else {"result": out, "cache": "hit", "query": query_id_}
            )
    if r["kind"] == "cypher":
        with open_store(db) as conn:
            rows = q.cypher(conn, r["text"], params=p, limit=max_rows)
        return {**rows, "cache": "miss", "query": query_id_}
    env = codemode.run(r["text"], db, params=p, max_rows=max_rows)
    return {**env, "cache": "miss", "query": query_id_}


def add_finding(conn, agent, about, text, query=None, data=None):
    """Context an agent learned about a node; links to the query that produced it."""
    q.require(conn, about)
    now = _now()
    fid = f"finding:{agent}:{now.strftime('%Y%m%dT%H%M%S%f')}"
    conn.execute(
        "MATCH (t {id: $about}) CREATE (f:Finding {id: $id, agent: $a, text: $txt, at: $at, data: $d, query: $q})-[:CONCERNS]->(t)",
        {
            "about": about,
            "id": fid,
            "a": agent,
            "txt": text,
            "at": now.isoformat(),
            "d": json.dumps(data or {}, default=str),
            "q": query or "",
        },
    )
    if query:
        conn.execute(
            "MATCH (f:Finding {id: $f}) MATCH (x:Query {id: $q}) MERGE (f)-[:FROM_QUERY]->(x)", {"f": fid, "q": query}
        )
    return {"finding": fid, "about": about}


def context(conn, id_: str):
    """What agents already know about a node: findings (newest first), saved queries that touched it, active leases on it."""
    f = q.run(
        conn,
        "MATCH (f:Finding)-[:CONCERNS]->({id: $i}) RETURN f.id AS id, f.agent AS agent, f.text AS text, f.at AS at, f.query AS query ORDER BY at DESC",
        {"i": id_},
        20,
    )["rows"]
    qs = q.run(
        conn,
        "MATCH (x:Query)-[:TOUCHED]->({id: $i}) RETURN x.id AS id, x.intent AS intent, x.description AS description, x.uses AS uses ORDER BY uses DESC",
        {"i": id_},
        10,
    )["rows"]
    ls = [x for x in coord.leases(conn)["leases"] if x["target"] == id_]
    return {"id": id_, "findings": f, "queries": qs, "leases": ls, "covered": bool(f)}


def coverage(conn, ids):
    """Compact batch check before splitting work: per id, who already reported on it and who holds it now."""
    f = {
        r["id"]: r["ag"]
        for r in q.run(
            conn,
            "MATCH (f:Finding)-[:CONCERNS]->(t) WHERE t.id IN $ids RETURN t.id AS id, collect(DISTINCT f.agent) AS ag",
            {"ids": ids},
            len(ids) + 1,
        )["rows"]
    }
    held = {x["target"]: x["agent"] for x in coord.leases(conn)["leases"] if x["target"] in ids}
    return [{"id": i, "covered_by": f.get(i, []), "held_by": held.get(i)} for i in ids]


def publish(fork_db, shared_db, agent, outcome="published findings"):
    """Merge this fork's Query/Finding delta (and any verdicts) into the shared store, holding a lease on every node a finding is about.
    A node another agent holds is skipped (its findings stay in the fork) and reported as a collision."""
    with open_store(fork_db) as c:
        recs = fk.delta(c)
    abouts = sorted({r["to"] for r in recs if r["kind"] == "edge" and r["type"] == "CONCERNS"})
    granted, refused = [], []
    with open_store(shared_db) as s:
        for a in abouts:
            g = coord.claim(s, agent, a, "review", "publish findings", 10)
            (granted if g.get("granted") else refused).append(
                {
                    "id": a,
                    **(
                        {"lease": g.get("lease") or _lease_of(s, agent, a)}
                        if g.get("granted")
                        else {"collisions": g["collisions"]}
                    ),
                }
            )
        keep_findings = {
            r["from"]
            for r in recs
            if r["kind"] == "edge" and r["type"] == "CONCERNS" and r["to"] in {x["id"] for x in granted}
        }
        blocked = {r["from"] for r in recs if r["kind"] == "edge" and r["type"] == "CONCERNS"} - keep_findings
        recs2 = [
            r
            for r in recs
            if not (r["kind"] == "node" and r["label"] == "Finding" and r["props"]["id"] in blocked)
            and not (r["kind"] == "edge" and (r["from"] in blocked or r["to"] in blocked))
            and not (r["kind"] == "node" and r["label"] == "Lease")
        ]
        merged = fk.merge(s, recs2)
        for g in granted:
            if g.get("lease"):
                coord.release(s, g["lease"], outcome)
    return {
        "merged": merged["added"],
        "already_present": merged["already_present"],
        "leased": len(granted),
        "collisions": refused,
    }


def _lease_of(conn, agent, target):
    r = q.run(
        conn,
        "MATCH (l:Lease {agent: $a, status: 'active'})-[:HOLDS]->({id: $t}) RETURN l.id AS id ORDER BY l.at DESC",
        {"a": agent, "t": target},
        1,
    )["rows"]
    return r[0]["id"] if r else None


def new_fork(shared_db, agent, work_dir) -> str:
    p = Path(work_dir) / f"{agent}.rl"
    if not p.exists():
        fk.fork(shared_db, p, agent)
    return str(p)
