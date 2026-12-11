"""Agent trajectory timeline and memory audit reads (Relate cookbook: agent-trajectory-timeline, agent-memory-audit).

The trace graph is (:Session)-[:HAS_CALL {ts, tokens}]->(:ToolCall)-[:CALLED]->(:Tool), ts an integer epoch-ms.
Single-anchor reads (one session, one typed hop, ORDER BY ts DESC LIMIT n) walk in ts order and stop after n.
Reads across sessions have no single anchor, so they sort and need a second key to be deterministic.
Gotchas from the recipe: a datetime ts silently returns the wrong order (constraints below refuse it);
use datetime.fromEpochMillis(ms), never datetime({epochMillis: ms}).
"""

from __future__ import annotations

import datetime as dt

SCHEMA = (
    "CREATE CONSTRAINT tool_name IF NOT EXISTS FOR (t:Tool) REQUIRE t.name IS UNIQUE",
    "CREATE CONSTRAINT has_call_tokens IF NOT EXISTS FOR ()-[h:HAS_CALL]-() REQUIRE h.tokens IS :: INTEGER",
)

_AT = "toString(datetime.fromEpochMillis(h.ts))"


def ensure(conn):
    from . import trace

    trace.ensure_schema(conn)
    for s in SCHEMA:
        conn.execute(s)


def _ms(iso: str) -> int:
    d = dt.datetime.fromisoformat(iso.replace("Z", "+00:00"))
    if d.tzinfo is None:
        d = d.replace(tzinfo=dt.UTC)
    return int(d.timestamp() * 1000)


def last_n(conn, session, n=10, skip=0):
    """The agent's per-turn read and its next page: one anchor, ordered walk, stops after skip + n."""
    rows = conn.execute(
        "MATCH (s:Session {id: $s})-[h:HAS_CALL]->(c:ToolCall) "
        f"RETURN c.seq AS seq, c.name AS tool, c.status AS status, h.tokens AS tokens, {_AT} AS at "
        "ORDER BY h.ts DESC SKIP $k LIMIT $n",
        {"s": session, "n": int(n), "k": int(skip)},
    ).fetchall()
    return [dict(r) for r in rows]


def since(conn, session, iso):
    """Everything after a cutoff (ISO timestamp), newest first. Bounded window: sorts what it keeps."""
    rows = conn.execute(
        "MATCH (s:Session {id: $s})-[h:HAS_CALL]->(c:ToolCall) WHERE h.ts > $ms "
        f"RETURN c.seq AS seq, c.name AS tool, c.status AS status, {_AT} AS at ORDER BY h.ts DESC",
        {"s": session, "ms": _ms(iso)},
    ).fetchall()
    return [dict(r) for r in rows]


def oldest(conn, session):
    """Ascending order finds a backfilled step even though it was written last."""
    rows = conn.execute(
        "MATCH (s:Session {id: $s})-[h:HAS_CALL]->(c:ToolCall) WITH h, c ORDER BY h.ts ASC LIMIT 1 "
        f"RETURN c.seq AS seq, h.ts AS ts, {_AT} AS at, c.name AS tool",
        {"s": session},
    ).fetchall()
    return dict(rows[0]) if rows else None


def budget(conn, session=None):
    """Tokens and calls per session. tokens sit on the relationship, so Call nodes are never touched."""
    rows = conn.execute(
        "MATCH (s:Session)-[h:HAS_CALL]->() WHERE $s IS NULL OR s.id = $s "
        "RETURN s.id AS session, count(h) AS calls, sum(coalesce(h.tokens, 0)) AS tokens ORDER BY tokens DESC, session",
        {"s": session},
    ).fetchall()
    return [dict(r) for r in rows]


def newest(conn, n=20):
    """Supervisor read: newest calls across all sessions. Two calls can share a millisecond, so ts alone is not a total order:
    the second and third sort keys (session, seq) make every page repeatable."""
    rows = conn.execute(
        "MATCH (s:Session)-[h:HAS_CALL]->(c:ToolCall) "
        f"RETURN s.id AS session, c.seq AS seq, c.name AS tool, c.status AS status, {_AT} AS at "
        "ORDER BY h.ts DESC, s.id, c.seq LIMIT $n",
        {"n": int(n)},
    ).fetchall()
    return [dict(r) for r in rows]


def lineage_all(conn, node_id):
    """Which committed call first wrote a node, in which session, and which reads (any session) returned it after that."""
    w = conn.execute(
        "MATCH (f {id: $i})<-[:TOUCHED]-(c:ToolCall {status: 'committed'})<-[h:HAS_CALL]-(s:Session) "
        "WITH f, s, c, h ORDER BY h.ts, s.id, c.seq LIMIT 1 "
        f"RETURN s.id AS session, c.seq AS wrote, c.name AS tool, c.ask AS ask, h.ts AS ts, {_AT} AS at",
        {"i": node_id},
    ).fetchall()
    if not w:
        return None
    out = dict(w[0])
    out["read_since"] = [
        dict(r)
        for r in conn.execute(
            "MATCH (f {id: $i})<-[:TOUCHED]-(c:ToolCall {status: 'read'})<-[h:HAS_CALL]-(s:Session) WHERE h.ts > $ts "
            f"RETURN s.id AS session, c.seq AS seq, {_AT} AS at ORDER BY h.ts, s.id, c.seq",
            {"i": node_id, "ts": out["ts"]},
        ).fetchall()
    ]
    return out


def failed(conn, n=20):
    """Calls that rolled back, with the error text. A rolled_back call touches nothing: its write left no trace behind."""
    rows = conn.execute(
        "MATCH (s:Session)-[h:HAS_CALL]->(c:ToolCall {status: 'rolled_back'}) "
        f"RETURN s.id AS session, c.seq AS seq, c.name AS tool, c.error AS error, {_AT} AS at ORDER BY h.ts DESC, s.id, c.seq LIMIT $n",
        {"n": int(n)},
    ).fetchall()
    return [dict(r) for r in rows]


def tool_cost(conn):
    """What each tool costs: calls, rows returned, tokens, failures."""
    rows = conn.execute(
        "MATCH (:Session)-[h:HAS_CALL]->(c:ToolCall) "
        "RETURN c.name AS tool, count(c) AS calls, sum(c.rows) AS rows, sum(coalesce(h.tokens, 0)) AS tokens, "
        "sum(CASE c.status WHEN 'rolled_back' THEN 1 ELSE 0 END) AS failed ORDER BY calls DESC, tool"
    ).fetchall()
    return [dict(r) for r in rows]


def migrate_datetime_ts(conn):
    """Rewrite HAS_CALL.ts written as datetimes to integer epoch-ms. Run before ensure(): the type constraint refuses a datetime."""
    n = conn.execute(
        "MATCH ()-[h:HAS_CALL]->() WHERE h.ts IS :: ZONED DATETIME SET h.ts = h.ts.epochMillis RETURN count(h) AS n"
    ).fetchall()[0]["n"]
    return {"migrated": n}


def backfill_tools(conn):
    """Give ToolCalls written before the Tool node existed their CALLED edge."""
    conn.execute(
        "MATCH (c:ToolCall) WHERE c.name IS NOT NULL MERGE (t:Tool {name: c.name}) ON CREATE SET t.id = 'tool:' + c.name MERGE (c)-[:CALLED]->(t)"
    )
    return {"tools": conn.execute("MATCH (t:Tool) RETURN count(t) AS n").fetchall()[0]["n"]}


S = {"type": "string"}
I = {"type": "integer"}  # noqa: E741
# "steps", not "timeline", and "call_audit", not "audit": sovctx_timeline (statute amendment history) and sovctx_audit
# (fact consistency checks) are mcp_server tools, and a cookbook verb of the same name would shadow them
VERBS = {
    "steps": (
        lambda conn, session=None, n=10, skip=0, since_iso=None: (
            since(conn, session or _session(), since_iso) if since_iso else last_n(conn, session or _session(), n, skip)
        ),
        [],
        ["session", "n", "skip", "since_iso"],
    ),
    "budget": (lambda conn, session=None: budget(conn, session), [], ["session"]),
    "recent": (lambda conn, n=20: newest(conn, n), [], ["n"]),
    "call_audit": (
        lambda conn, id=None: lineage_all(conn, id) if id else {"failed": failed(conn), "tools": tool_cost(conn)},
        [],
        ["id"],
    ),
}
_P = {"session": S, "n": I, "skip": I, "since_iso": S, "id": S}
_DOC = {
    "steps": "This agent's own steps, newest first: last n, the next page (skip), or everything since an ISO cutoff (since_iso).",
    "budget": "Calls and tokens per session (tokens are recorded on each call's edge).",
    "recent": "The newest tool calls across all sessions, with a stable tie-break.",
    "call_audit": "With id: which committed call wrote that node and which reads returned it since. Without: failed calls with errors, and per-tool cost.",
}
MCP_TOOLS = {f"sovctx_{v}": (_DOC[v], {k: _P[k] for k in req + opt}, req) for v, (_f, req, opt) in VERBS.items()}


def _session():
    from . import cookbookapi

    return cookbookapi.session()
