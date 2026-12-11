"""Tool-call provenance in the same graph and the same statement as the write (Relate cookbook: tool-call-provenance).

Only write tools are traced: read tools stay read-only, so the server keeps running with `--read-only` and one writer per store holds.
A ToolCall exists only if the write it describes committed; a failed call is recorded on its own as rolled_back.
"""

from __future__ import annotations

import datetime as dt
import hashlib

from .queries import QueryError, require
from .reason import VERDICTS

SCHEMA = (
    "CREATE CONSTRAINT session_id IF NOT EXISTS FOR (s:Session) REQUIRE s.id IS UNIQUE",
    "CREATE CONSTRAINT call_key IF NOT EXISTS FOR (c:ToolCall) REQUIRE (c.session, c.seq) IS NODE KEY",
    "CREATE CONSTRAINT has_call_ts IF NOT EXISTS FOR ()-[h:HAS_CALL]-() REQUIRE h.ts IS :: INTEGER",
    "CREATE CONSTRAINT has_call_ts_nn IF NOT EXISTS FOR ()-[h:HAS_CALL]-() REQUIRE h.ts IS NOT NULL",
    "CREATE CONSTRAINT tool_name IF NOT EXISTS FOR (t:Tool) REQUIRE t.name IS UNIQUE",
    "CREATE CONSTRAINT has_call_tokens IF NOT EXISTS FOR ()-[h:HAS_CALL]-() REQUIRE h.tokens IS :: INTEGER",
)

_TRACER = """
WITH collect(answer) AS answers, collect(touched) AS touched
MERGE (s:Session {id: $call.session})
CREATE (s)-[:HAS_CALL {ts: $call.ts, tokens: $call.tokens}]->
       (c:ToolCall {id: $call.id, session: $call.session, seq: $call.seq, name: $call.tool,
                    ask: $call.ask, status: $call.status, rows: size(answers)})
MERGE (tl:Tool {name: $call.tool}) ON CREATE SET tl.id = 'tool:' + $call.tool
CREATE (c)-[:CALLED]->(tl)
FOREACH (n IN reduce(ns = [], t IN touched | ns + [x IN t WHERE x IS NOT NULL]) |
         MERGE (c)-[:TOUCHED]->(n))
WITH answers
UNWIND answers AS answer
RETURN answer
"""


def ensure_schema(conn):
    for stmt in SCHEMA:
        conn.execute(stmt)


def _now_ms():
    return int(dt.datetime.now(dt.UTC).timestamp() * 1000)


def next_seq(conn, session):
    r = conn.execute(
        "MATCH (c:ToolCall {session: $s}) RETURN coalesce(max(c.seq), 0) + 1 AS n", {"s": session}
    ).fetchall()
    return r[0]["n"]


def traced(conn, session, tool, ask, inner, params, status="committed", seq=None, tokens=0):
    """Run `inner` (Cypher that returns `answer` and `touched`) and write its ToolCall in one statement."""
    seq = seq if seq is not None else next_seq(conn, session)
    call = {
        "id": f"call:{session}:{seq}",
        "session": session,
        "seq": seq,
        "tool": tool,
        "ask": ask or "",
        "ts": _now_ms(),
        "status": status,
        "tokens": int(tokens),
    }
    try:
        rows = conn.execute("CALL () {\n" + inner + "\n}" + _TRACER, {**params, "call": call}).fetchall()
        return [r["answer"] for r in rows]
    except Exception as e:
        if "call_key" in str(e):  # a retried call: the audit row refused the duplicate and took the write with it
            raise
        conn.execute(
            "MERGE (s:Session {id: $call.session}) MERGE (tl:Tool {name: $call.tool}) ON CREATE SET tl.id = 'tool:' + $call.tool "
            "CREATE (s)-[:HAS_CALL {ts: $call.ts, tokens: $call.tokens}]->"
            "(c:ToolCall {id: $call.id, session: $call.session, seq: $call.seq, name: $call.tool, ask: $call.ask, status: 'rolled_back', rows: 0, error: $e}) "
            "CREATE (c)-[:CALLED]->(tl)",
            {"call": {**call, "status": "rolled_back"}, "e": str(e)[:300]},
        )
        raise


def review(conn, session, ask, target, verdict, reason, author="agent", seq=None):
    """Traced twin of reason.review: the Disposition and its ToolCall commit together."""
    if verdict not in VERDICTS:
        raise QueryError(f"verdict must be one of {VERDICTS}", "pass confirmed, dismissed or needs-info")
    if not (reason or "").strip():
        raise QueryError("a reason is required", "say why, in one sentence; reasons are the audit trail")
    require(conn, target)
    now = dt.datetime.now(dt.UTC)
    # the id carries the writer, so two agents recording at the same instant never share one; the same write twice is one record
    did = f"disp:{now.strftime('%Y%m%dT%H%M%S%f')}:{hashlib.sha256('|'.join([target, author, verdict, reason]).encode()).hexdigest()[:8]}"
    inner = (
        "MATCH (t {id: $t}) CREATE (d:Disposition {id: $i, verdict: $v, reason: $r, author: $a, at: $at, ts: $ts, derivation: ''})-[:DISPOSES]->(t) "
        "RETURN {created: d.id, on: t.id, verdict: d.verdict} AS answer, [d, t] AS touched"
    )
    out = traced(
        conn,
        session,
        "sovctx_review",
        ask,
        inner,
        {
            "t": target,
            "i": did,
            "v": verdict,
            "r": reason,
            "a": author,
            "at": now.isoformat(),
            "ts": int(now.timestamp() * 1000),
        },
        seq=seq,
    )
    return out[0]


def remember(conn, session, ask, target, text, author="agent", seq=None):
    """Traced twin of queries.remember: the Note and its ToolCall commit together."""
    if not (text or "").strip():
        raise QueryError("empty note", "pass non-empty text")
    require(conn, target)
    now = dt.datetime.now(dt.UTC)
    nid = f"note:{now.strftime('%Y%m%dT%H%M%S%f')}"
    inner = (
        "MATCH (t {id: $t}) CREATE (n:Note {id: $n, text: $x, author: $a, at: $at})-[:NOTE_ON]->(t) "
        "RETURN {created: n.id, on: t.id} AS answer, [n, t] AS touched"
    )
    return traced(
        conn,
        session,
        "sovctx_remember",
        ask,
        inner,
        {"t": target, "n": nid, "x": text, "a": author, "at": now.isoformat()},
        seq=seq,
    )[0]


def calls(conn, session, n=20):
    """Latest n calls of a session, newest first, with the labels each touched."""
    rows = conn.execute(
        "MATCH (s:Session {id: $s})-[h:HAS_CALL]->(c:ToolCall) "
        "RETURN c.seq AS seq, c.name AS tool, c.status AS status, toString(datetime.fromEpochMillis(h.ts)) AS at, "
        "COLLECT { MATCH (c)-[:TOUCHED]->(x) RETURN labels(x)[0] AS label ORDER BY label } AS touched "
        "ORDER BY h.ts DESC, c.seq DESC LIMIT $n",
        {"s": session, "n": int(n)},
    ).fetchall()
    return [dict(r) for r in rows]


def lineage(conn, node_id):
    """Which committed call first touched a node, and which reads have returned it since."""
    rows = conn.execute(
        "MATCH (f {id: $i})<-[:TOUCHED]-(w:ToolCall {status: 'committed'}) WITH f, w ORDER BY w.session, w.seq LIMIT 1 "
        "RETURN w.session AS session, w.seq AS wrote, w.name AS tool, w.ask AS ask, "
        "COLLECT { MATCH (f)<-[:TOUCHED]-(r:ToolCall {status: 'read'}) WHERE r.session = w.session AND r.seq > w.seq RETURN r.seq AS seq ORDER BY seq } AS read_since",
        {"i": node_id},
    ).fetchall()
    return dict(rows[0]) if rows else None
