"""Cookbook-aligned features: traced writes, bitemporal belief, migration rehearsal, hybrid recall. Fresh temp stores; the committed store is never opened for writing."""

import time

import pytest
import relate

from sovctx import bitemporal, hybrid2, rehearse, trace
from sovctx.embed import hash_embed
from sovctx.queries import QueryError


@pytest.fixture()
def conn(tmp_path):
    c = relate.connect(str(tmp_path / "t.rl"))
    c.execute(
        "CREATE (:Statute {id: 's1', text: 'sales tax on groceries'}), (:Statute {id: 's2', text: 'franchise tax report'})"
    )
    c.execute("MATCH (a {id:'s1'}) MATCH (b {id:'s2'}) CREATE (a)-[:RELATED]->(b)")
    trace.ensure_schema(c)
    yield c
    c.close()


def test_review_and_trace_commit_together(conn):
    out = trace.review(conn, "s1", "is it stale?", "s1", "confirmed", "amended 2024")
    assert out["verdict"] == "confirmed"
    rows = trace.calls(conn, "s1")
    assert [(r["seq"], r["status"], r["touched"]) for r in rows] == [(1, "committed", ["Disposition", "Statute"])]
    assert trace.lineage(conn, out["created"])["wrote"] == 1


def test_retry_with_same_seq_is_refused_and_leaves_nothing(conn):
    trace.review(conn, "s1", "q", "s1", "confirmed", "r", seq=1)
    with pytest.raises(Exception, match="call_key"):
        trace.review(conn, "s1", "q", "s1", "dismissed", "again", seq=1)
    assert conn.execute("MATCH (d:Disposition) RETURN count(*) AS n").fetchall()[0]["n"] == 1
    assert conn.execute("MATCH (c:ToolCall) RETURN count(*) AS n").fetchall()[0]["n"] == 1


def test_failed_call_is_recorded_rolled_back_with_no_write(conn):
    with pytest.raises(relate.Error):
        trace.traced(
            conn,
            "s2",
            "sovctx_remember",
            "boom",
            "MATCH (t {id:'s1'}) CREATE (n:Note {id:'x', v: 1 / $z}) RETURN {a: 1} AS answer, [n] AS touched",
            {"z": 0},
        )
    assert conn.execute("MATCH (n:Note) RETURN count(*) AS n").fetchall()[0]["n"] == 0
    r = trace.calls(conn, "s2")
    assert r[0]["status"] == "rolled_back" and r[0]["touched"] == []


def test_ts_must_be_integer_and_call_needs_seq(conn):
    conn.execute("CREATE (:Session {id: 'z'})")
    with pytest.raises(relate.Error):
        conn.execute(
            "MATCH (s:Session {id:'z'}) CREATE (s)-[:HAS_CALL {ts: datetime('2026-01-01T00:00:00Z')}]->(:ToolCall {session:'z', seq: 1})"
        )
    with pytest.raises(relate.Error):
        conn.execute("MATCH (s:Session {id:'z'}) CREATE (s)-[:HAS_CALL {ts: 1}]->(:ToolCall {session:'z'})")


def test_review_validation_precedes_any_write(conn):
    with pytest.raises(QueryError):
        trace.review(conn, "s1", "q", "s1", "maybe", "r")
    with pytest.raises(QueryError):
        trace.review(conn, "s1", "q", "s1", "confirmed", "  ")
    assert trace.calls(conn, "s1") == []


def test_believed_as_of_hides_later_verdicts(conn):
    for at, v, who in [
        ("2026-12-01T10:00:00+00:00", "needs-info", "a"),
        ("2026-12-05T10:00:00+00:00", "confirmed", "a"),
    ]:
        conn.execute(
            "MATCH (t {id:'s1'}) CREATE (:Disposition {id: $i, verdict: $v, reason: 'r', author: $a, at: $at})-[:DISPOSES]->(t)",
            {"i": "d" + at, "v": v, "a": who, "at": at},
        )
    early = bitemporal.believed(conn, "s1", "2026-12-02")
    assert early["state"] == "needs-info" and len(early["learned_later"]) == 1
    assert bitemporal.believed(conn, "s1", "2026-12-06T00:00:00Z")["state"] == "confirmed"
    assert bitemporal.believed(conn, "s1", "2026-11-01")["state"] == "no-verdict"
    assert [r["verdict"] for r in bitemporal.timeline(conn, "s1")] == ["needs-info", "confirmed"]
    with pytest.raises(QueryError):
        bitemporal.believed(conn, "s1", "yesterday-ish")


def test_lag_sign():
    assert bitemporal.lag_days("2026-01-01", "2026-03-01") == 59  # learned late
    assert bitemporal.lag_days("2026-03-01", "2026-01-01") == -59  # planned ahead


def test_rehearsal_catches_lost_links_that_counts_hide(conn):
    before = rehearse.fingerprint(conn)
    # the "migration": swap the link for another with the same edge count; node and edge counts still match
    conn.execute("MATCH ()-[r:RELATED]->() DELETE r")
    conn.execute("MATCH (a {id:'s2'}) MATCH (b {id:'s1'}) CREATE (a)-[:RELATED]->(b)")
    after = rehearse.fingerprint(conn)
    assert before["nodes"] == after["nodes"] and before["edges"] == after["edges"]
    v = rehearse.compare(before, after)
    assert v["verdict"] == "FAIL" and v["lost_edges"] == 1
    rehearse.restore(conn, before, after)
    rehearse.restore(conn, before, after)  # second run changes nothing
    assert rehearse.compare(before, rehearse.fingerprint(conn), may_add_types=("RELATED",))["lost_edges"] == 0


def test_rehearsal_passes_a_declared_additive_load(conn):
    before = rehearse.fingerprint(conn)
    conn.execute("CREATE (:Event {id: 'e1'})")
    conn.execute("MATCH (e {id:'e1'}) MATCH (s {id:'s1'}) CREATE (e)-[:AMENDS]->(s)")
    after = rehearse.fingerprint(conn)
    assert rehearse.compare(before, after)["verdict"] == "FAIL"  # undeclared label and type
    assert rehearse.compare(before, after, may_add_labels=("Event",), may_add_types=("AMENDS",))["verdict"] == "PASS"


def test_hybrid_rrf_follows_to_amendment_after_decision(conn):
    dim = 256
    conn.execute(
        "CREATE (:Opinion {id: 'o1', text: 'Allen v. People', holding: 'grocery sales are exempt from sales tax', decided: '2015-01-01'}), "
        "(:Opinion {id: 'o2', text: 'Baker v. State', holding: 'franchise report deadline is strict', decided: '2015-01-01'})"
    )
    conn.execute("MATCH (o {id:'o1'}) MATCH (s) WHERE s.id IN ['s1', 's2'] CREATE (o)-[:RESTS_ON]->(s)")
    conn.execute("MATCH (s {id:'s2'}) CREATE (:Event {id: 'e3', start_d: date('2021-05-05')})-[:AMENDS]->(s)")
    for o in ("o1", "o2"):
        h = "grocery sales are exempt from sales tax" if o == "o1" else "franchise report deadline is strict"
        conn.execute(
            "MATCH (n:Opinion {id: $i}) SET n.vec = vector($v, 256, FLOAT32)", {"i": o, "v": hash_embed(h, dim)}
        )
    conn.execute(
        "CREATE VECTOR INDEX vec_opinion IF NOT EXISTS FOR (n:Opinion) ON (n.vec) OPTIONS {indexConfig: {`vector.dimensions`: 256, `vector.similarity_function`: 'cosine'}}"
    )
    hybrid2.ensure_fulltext(conn)
    for i, d in [("e0", "2010-01-01"), ("e1", "2019-03-01"), ("e2", "2024-07-01")]:
        conn.execute("MATCH (s {id:'s1'}) CREATE (:Event {id: $i, start_d: date($d)})-[:AMENDS]->(s)", {"i": i, "d": d})
    time.sleep(0.2)
    out = hybrid2.recall(
        conn, "grocery sales exempt", k=3, vec=hash_embed("grocery sales are exempt from sales tax", dim)
    )
    top = out["rows"][0]
    assert top["id"] == "o1" and sorted(top["statutes"]) == ["s1", "s2"]
    assert [r["id"] for r in out["rows"]].count(
        "o1"
    ) == 1  # one row per decision, however many statutes or amendments it has
    assert (
        top["amended_after"] == "e2" and top["amended_effective"] == "2024-07-01"
    )  # e0 predates the decision and is ignored
    assert out["rows"][1]["amended_after"] is None  # an opinion resting on nothing has no later amendment
    with pytest.raises(QueryError):
        hybrid2.recall(conn, "  ")


def test_fuzzy_resolution_bands_and_blocking(tmp_path):
    from sovctx import resolve2

    c = relate.connect(str(tmp_path / "r.rl"))
    c.execute(
        "CREATE (:Statute {id: 'a', text: 'Tex. Tax Code § 151.052', aliases: ['Tex. Tax Code § 151.052', 'Texas Tax Code § 151.052']}), "
        "(:Statute {id: 'b', text: 'Tex. Penal Code § 151.052', aliases: ['Tex. Penal Code § 151.052']}), "
        "(:Statute {id: 'c', text: 'Tex. Tax Code § 151.053', aliases: ['Tex. Tax Code § 151.053']})"
    )
    out = resolve2.resolve_fuzzy(c, "Texs Tax Cod 151.052")
    ids = [r["id"] for r in out["candidates"]]
    assert ids[0] == "a" and out["candidates"][0]["band"] == "review"  # two typos: a person confirms
    assert resolve2.resolve_fuzzy(c, "Texas Tax Code sec 151.052")["candidates"][0]["band"] == "match"
    assert "c" not in ids  # a different section is blocked, however similar the name
    assert out["auto_merge"] is False
    with pytest.raises(QueryError):
        resolve2.resolve_fuzzy(c, "Texas Tax Code")
    c.close()


def test_fuzzy_exact_section_blocking_suffix_letters_and_bounded_score(tmp_path):
    from sovctx import resolve2

    c = relate.connect(str(tmp_path / "r2.rl"))
    c.execute(
        "CREATE (:Statute {id: 'p', text: 'Cal. Civ. Proc. Code § 1161', aliases: ['Cal. Civ. Proc. Code § 1161']}), "
        "(:Statute {id: 'q', text: 'Cal. Civ. Proc. Code § 1161.1', aliases: ['Cal. Civ. Proc. Code § 1161.1']}), "
        "(:Statute {id: 'u', text: '15 U.S.C. § 1692a', aliases: ['15 U.S.C. § 1692a']})"
    )
    out = resolve2.resolve_fuzzy(c, "A Cal. Civ. Proc. Code 1161")["candidates"]
    assert [r["id"] for r in out] == ["p"] and all(r["dice"] <= 1.0 for r in out)
    assert (
        resolve2.resolve_fuzzy(c, "15 U.S.C. 1692a")["candidates"][0]["id"] == "u"
    )  # letter suffix is part of the section
    c.close()


def test_fingerprint_keeps_edges_between_nodes_without_ids(conn):
    conn.execute("CREATE (:Anon)-[:LINKS]->(:Anon), (:Anon)-[:LINKS]->(:Anon)")
    assert len(rehearse.fingerprint(conn)["triples"]) == 3  # two anonymous edges stay distinct


def test_hybrid_without_index_says_how_to_build_it(conn):
    with pytest.raises(QueryError) as e:
        hybrid2.recall(conn, "grocery sales")
    assert "CREATE FULLTEXT INDEX opinion_holding_t" in e.value.hint


def test_traced_remember_and_validation(conn):
    out = trace.remember(conn, "s9", "note this", "s1", "check section 2", author="a")
    assert out["on"] == "s1" and trace.calls(conn, "s9")[0]["touched"] == ["Note", "Statute"]
    with pytest.raises(QueryError):
        trace.remember(conn, "s9", "q", "s1", "  ")
    with pytest.raises(QueryError):
        trace.remember(conn, "s9", "q", "missing-id", "text")
