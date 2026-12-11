import time

import pytest
import relate

from sovctx import cookbookapi, timeline, trace


@pytest.fixture()
def conn(tmp_path):
    c = relate.connect(str(tmp_path / "t.rl"))
    timeline.ensure(c)
    yield c
    c.close()


def _call(conn, session, seq, tool="sovctx_remember", tokens=0, ts=None):
    c = {
        "id": f"call:{session}:{seq}",
        "session": session,
        "seq": seq,
        "tool": tool,
        "ask": "q",
        "ts": ts or int(time.time() * 1000),
        "status": "committed",
        "tokens": tokens,
    }
    conn.execute(
        "CALL () { CREATE (x:Thing {id: $tid}) RETURN {ok: 1} AS answer, [x] AS touched }" + trace._TRACER,
        {"call": c, "tid": f"thing:{session}:{seq}"},
    )


def test_constraints_refuse_datetime_ts_and_missing_ts(conn):
    conn.execute("CREATE (:Session {id:'s'})")
    for bad in ("{ts: datetime('2024-01-07T00:00:00Z')}", "{tokens: 1}"):
        with pytest.raises(Exception, match="(?i)constraint"):
            conn.execute(
                f"MATCH (s:Session {{id:'s'}}) CREATE (s)-[:HAS_CALL {bad}]->(:ToolCall {{id:'x', session:'s', seq: 9}})"
            )


def test_last_n_page_and_since(conn):
    for i in range(1, 8):
        _call(conn, "s1", i, ts=1_700_000_000_000 + i * 1000)
    assert [r["seq"] for r in timeline.last_n(conn, "s1", 3)] == [7, 6, 5]
    assert [r["seq"] for r in timeline.last_n(conn, "s1", 3, skip=3)] == [4, 3, 2]
    cut = "2023-11-14T22:13:23Z"  # 1_700_000_003_000 ms
    assert [r["seq"] for r in timeline.since(conn, "s1", cut)] == [7, 6, 5, 4]


def test_oldest_finds_backfilled_step_written_last(conn):
    for i in (1, 2, 3):
        _call(conn, "s1", i, ts=1_700_000_000_000 + i * 1000)
    _call(conn, "s1", 4, ts=1_700_000_000_000)  # written last, oldest timestamp
    o = timeline.oldest(conn, "s1")
    assert o["seq"] == 4 and o["at"].startswith("2023-11-14T22:13:20")


def test_budget_and_tool_cost_use_edge_tokens(conn):
    _call(conn, "s1", 1, tokens=100)
    _call(conn, "s1", 2, tool="sovctx_review", tokens=50)
    _call(conn, "s2", 1, tokens=30)
    b = {r["session"]: r for r in timeline.budget(conn)}
    assert b["s1"]["tokens"] == 150 and b["s1"]["calls"] == 2 and b["s2"]["tokens"] == 30
    cost = {r["tool"]: r for r in timeline.tool_cost(conn)}
    assert cost["sovctx_remember"]["calls"] == 2 and cost["sovctx_remember"]["tokens"] == 130
    assert conn.execute("MATCH (t:Tool) RETURN count(t) AS n").fetchall()[0]["n"] == 2  # one Tool node per name


def test_newest_across_sessions_has_a_stable_tie_break(conn):
    same = 1_700_000_000_000
    for s in ("sb", "sa", "sc"):
        _call(conn, s, 1, ts=same)
    first = [r["session"] for r in timeline.newest(conn, 3)]
    assert first == ["sa", "sb", "sc"] == [r["session"] for r in timeline.newest(conn, 3)]
    assert [r["session"] for r in timeline.newest(conn, 2)] == ["sa", "sb"]  # a page is a prefix of the whole


def test_traced_writes_tool_and_tokens_and_rollback_is_recorded(conn):
    conn.execute("CREATE (:Entity {id:'e1'})")
    n = trace.remember(conn, "s9", "why", "e1", "hello")
    assert n["on"] == "e1"
    assert (
        conn.execute(
            "MATCH (:Session {id:'s9'})-[h:HAS_CALL]->(c:ToolCall)-[:CALLED]->(:Tool {name:'sovctx_remember'}) RETURN h.tokens AS t"
        ).fetchall()[0]["t"]
        == 0
    )
    with pytest.raises(Exception):  # noqa: B017
        trace.traced(conn, "s9", "sovctx_bad", "q", "MATCH (x) RETURN 1/0 AS answer, [x] AS touched", {})
    f = timeline.failed(conn)
    assert f and f[0]["tool"] == "sovctx_bad" and f[0]["error"]
    assert (
        conn.execute("MATCH (c:ToolCall {status:'rolled_back'})-[:TOUCHED]->() RETURN count(c) AS n").fetchall()[0]["n"]
        == 0
    )


def test_lineage_all_finds_writer_and_reads_in_other_sessions(conn):
    conn.execute("CREATE (:Entity {id:'e1'})")
    note = trace.remember(conn, "writer", "why", "e1", "hello")["created"]
    r = {
        "id": "call:reader:1",
        "session": "reader",
        "seq": 1,
        "tool": "sovctx_recall",
        "ask": "q",
        "ts": int(time.time() * 1000) + 5,
        "status": "read",
        "tokens": 7,
    }
    conn.execute(
        "CALL () { MATCH (n {id: $n}) RETURN {ok: 1} AS answer, [n] AS touched }" + trace._TRACER,
        {"call": r, "n": note},
    )
    L = timeline.lineage_all(conn, note)
    assert L["session"] == "writer" and L["tool"] == "sovctx_remember" and L["read_since"][0]["session"] == "reader"


def test_migration_from_datetime_ts_then_constraints(tmp_path):
    c = relate.connect(str(tmp_path / "old.rl"))
    c.execute(
        "CREATE (s:Session {id:'s'})-[:HAS_CALL {ts: datetime('2024-01-07T00:00:00Z')}]->(:ToolCall {id:'c1', session:'s', seq:1, name:'t'})"
    )
    assert timeline.migrate_datetime_ts(c) == {"migrated": 1}
    timeline.ensure(c)  # type constraint now succeeds
    assert c.execute("MATCH ()-[h:HAS_CALL]->() RETURN h.ts AS ts").fetchall()[0]["ts"] == 1704585600000
    assert timeline.backfill_tools(c)["tools"] == 1
    c.close()


def test_registry_exposes_new_verbs_and_dispatches(conn):
    for k in ("steps", "budget", "recent", "call_audit"):
        assert k in cookbookapi.VERBS and f"sovctx_{k}" in cookbookapi.MCP_TOOLS
    _call(conn, cookbookapi.session(), 1)
    out = cookbookapi.lookup(conn, "sovctx_steps", {"n": 5})()
    assert out and out[0]["seq"] == 1
    assert "tools" in cookbookapi.lookup(conn, "sovctx_call_audit", {})()
    assert cookbookapi.lookup(conn, "sovctx_audit", {}) is None  # sovctx_audit stays the fact consistency check
