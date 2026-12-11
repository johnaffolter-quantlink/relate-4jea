"""Per-agent working copies and a delta that syncs decisions up to a shared graph.

Architecture (matches how Relate and Neo4j divide the work):
  committed store  ->  fork (private, fast, disposable Relate copy per agent or conversation)
  agent works in the fork: search, Cypher, flags, verdicts, leases, notes, SIM edits
  delta            ->  only what the agent WROTE, as JSON lines, each record stamped with fork id, agent and base fingerprint
  shared layer     ->  Neo4j via `delta-cypher` (MERGE by id, idempotent, provenance kept on every node), or another Relate store via `merge`
Facts (statutes, events, opinions) are never in a delta; only decisions are. Opposite verdicts from different forks are both kept (append-only)
and surface as disputes (`conflicts`), never as silent overwrites. Merging the same delta twice changes nothing.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import shutil
from pathlib import Path

from . import coord
from . import queries as q
from .db import open_store

WRITE_LABELS = [
    "Disposition",
    "Lease",
    "Note",
    "Problem",
    "Edit",
    "Rationale",
    "Prediction",
    "Observation",
    "EvalContext",
    "Session",
    "ToolCall",
    "Tool",
    "Context",
    "Tag",
]


def _fingerprint(path):
    h = hashlib.sha256()
    p = Path(path)
    h.update(str(p.stat().st_size).encode())
    with open(p, "rb") as f:
        h.update(f.read(1 << 20))
    return h.hexdigest()[:16]


def _write_ids(conn):
    ids = set()
    for lab in WRITE_LABELS:
        ids |= {r["id"] for r in q.run(conn, f"MATCH (n:{lab}) RETURN n.id AS id", limit=10**7)["rows"]}
    return ids


def fork(src, dest, agent):
    """Copy the store for one agent. The copy remembers which write-label nodes already existed (base) so the delta is only new work."""
    if not agent.strip():
        raise q.QueryError("agent name required", "name the agent so provenance says who wrote what")
    dest = Path(dest)
    if dest.exists():
        raise q.QueryError(f"{dest} exists", "pick a new path; forks are disposable, not reused")
    with open_store(src) as c:
        base_ids = sorted(_write_ids(c))
    fp = _fingerprint(src)
    shutil.copyfile(src, dest)
    fid = f"fork:{agent}:{dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%S')}"
    with open_store(dest) as c:
        c.execute(
            "CREATE (f:Fork {id: $i, agent: $a, base: $b, at: $t, base_ids: $ids})",
            {
                "i": fid,
                "a": agent,
                "b": fp,
                "t": dt.datetime.now(dt.timezone.utc).isoformat(),
                "ids": json.dumps(base_ids),
            },
        )
    return {"fork": fid, "path": str(dest), "base": fp, "bytes": dest.stat().st_size}


def delta(conn):
    """Everything the agent wrote since the fork, with provenance. Returns a list of JSON-able records."""
    f = q.run(
        conn,
        "MATCH (f:Fork) RETURN f.id AS id, f.agent AS agent, f.base AS base, f.base_ids AS base_ids ORDER BY f.at DESC LIMIT 1",
    )["rows"]
    if not f:
        raise q.QueryError("not a fork", "create one with `sovctx fork --out PATH --agent NAME`")
    f = f[0]
    base = set(json.loads(f["base_ids"]))
    prov = {"fork": f["id"], "agent": f["agent"], "base": f["base"]}
    out, new = [], set()
    for lab in WRITE_LABELS:
        for r in q.run(conn, f"MATCH (n:{lab}) RETURN properties(n) AS p", limit=10**7)["rows"]:
            if r["p"]["id"] not in base:
                new.add(r["p"]["id"])
                out.append({"kind": "node", "label": lab, "props": r["p"], "prov": prov})
    if new:
        for r in q.run(
            conn,
            "MATCH (a)-[r]->(b) WHERE a.id IN $i OR b.id IN $i RETURN a.id AS a, labels(a)[0] AS al, type(r) AS t, b.id AS b, labels(b)[0] AS bl",
            {"i": sorted(new)},
            10**7,
        )["rows"]:
            out.append(
                {
                    "kind": "edge",
                    "type": r["t"],
                    "from": r["a"],
                    "from_label": r["al"],
                    "to": r["b"],
                    "to_label": r["bl"],
                    "prov": prov,
                }
            )
    return out


def state_vector(conn):
    """The ids of every record the writers put here (Yjs: the state vector). A peer or a snapshot that holds these needs
    nothing more from this store."""
    return sorted(_write_ids(conn))


def _exists(conn, id_):
    return bool(q.run(conn, "MATCH (n {id: $i}) RETURN n.id AS id LIMIT 1", {"i": id_})["rows"])


def merge(conn, records):
    """Apply a delta to another Relate store. Idempotent by id; edges to missing endpoints are reported, not invented."""
    added = skipped = 0
    dangling = []
    conn.autocommit = False
    try:
        for r in (x for x in records if x["kind"] == "node"):
            if _exists(conn, r["props"]["id"]):
                skipped += 1
                continue
            props = {k: v for k, v in r["props"].items() if v is not None}
            props.update({"fork": r["prov"]["fork"], "agent_fork": r["prov"]["agent"]})
            sets = ", ".join(f"{k}: ${k}" for k in props)
            conn.execute(f"CREATE (n:{r['label']} {{{sets}}})", props)
            added += 1
        for r in (x for x in records if x["kind"] == "edge"):
            if not (_exists(conn, r["from"]) and _exists(conn, r["to"])):
                dangling.append({"type": r["type"], "from": r["from"], "to": r["to"]})
                continue
            if q.run(
                conn,
                f"MATCH (a {{id: $a}})-[r:{r['type']}]->(b {{id: $b}}) RETURN count(r) AS n",
                {"a": r["from"], "b": r["to"]},
            )["rows"][0]["n"]:
                continue
            conn.execute(
                f"MATCH (a {{id: $a}}) MATCH (b {{id: $b}}) CREATE (a)-[:{r['type']}]->(b)",
                {"a": r["from"], "b": r["to"]},
            )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.autocommit = True
    return {
        "added": added,
        "already_present": skipped,
        "dangling_edges": dangling,
        "disputes": coord.conflicts(conn)["disputed"],
    }


def delta_cypher(records):
    """Neo4j script for the shared layer: MERGE by id (idempotent), provenance as properties on every node, never overwrites existing ones."""
    L = [
        "// sovctx delta for the shared Neo4j layer. Safe to run twice: nodes and edges are MERGEd by id; existing nodes keep their properties.",
        "CREATE CONSTRAINT sovctx_id_" + "disposition IF NOT EXISTS FOR (n:Disposition) REQUIRE n.id IS UNIQUE;",
    ]
    for lab in WRITE_LABELS[1:]:
        L.append(f"CREATE CONSTRAINT sovctx_id_{lab.lower()} IF NOT EXISTS FOR (n:{lab}) REQUIRE n.id IS UNIQUE;")
    for r in (x for x in records if x["kind"] == "node"):
        props = {k: v for k, v in r["props"].items() if k != "id" and v is not None}
        props.update({"fork": r["prov"]["fork"], "forked_agent": r["prov"]["agent"], "base": r["prov"]["base"]})
        L.append(f"MERGE (n:{r['label']} {{id: {q._s(r['props']['id'])}}}) ON CREATE SET n += {q._lit(props)};")
    for r in (x for x in records if x["kind"] == "edge"):
        L.append(
            f"MATCH (a {{id: {q._s(r['from'])}}}) MATCH (b {{id: {q._s(r['to'])}}}) MERGE (a)-[:{r['type']}]->(b);"
        )
    L += [
        "// disputes in the shared layer: different people or agents, opposite final verdicts",
        "// MATCH (d1:Disposition)-[:DISPOSES]->(t)<-[:DISPOSES]-(d2:Disposition) WHERE d1.author < d2.author AND d1.verdict <> d2.verdict AND d1.verdict IN ['confirmed','dismissed'] AND d2.verdict IN ['confirmed','dismissed'] AND NOT d1.author STARTS WITH 'model:' AND NOT d2.author STARTS WITH 'model:' RETURN t.id, d1.author, d1.verdict, d2.author, d2.verdict;",
    ]
    return "\n".join(L) + "\n"


def working_db(base, agent, write):
    """Where an agent should open the store. Reads use the agent's private fork once it exists, else the shared file.
    The first write forks the shared store into store/work/<agent>.rl (gitignored), so tools never modify the committed file.
    Set SOVCTX_WORK to move the work directory. `sovctx delta` and `merge` carry a fork's work back."""
    safe = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in str(agent))[:40] or "agent"
    wd = Path(os.environ.get("SOVCTX_WORK") or Path(base).parent / "work")
    path = wd / f"{safe}.rl"
    if path.exists():
        return str(path)
    if not write:
        return str(base)
    wd.mkdir(parents=True, exist_ok=True)
    fork(base, path, safe)
    return str(path)
