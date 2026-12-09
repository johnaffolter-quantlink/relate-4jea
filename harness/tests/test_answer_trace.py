"""One trace per answer: gates, scores, rubric, receipt, alignment, saved on the session's ToolCall."""

import shutil

import pytest
from sovharness import answer_trace as A

from sovctx.db import open_store

GOOD = "Is Williams v. Lara still good law?"


@pytest.fixture(scope="module")
def conn(tmp_path_factory, db):
    work = tmp_path_factory.mktemp("trace") / "w.rl"
    shutil.copy(db, work)
    with open_store(str(work)) as c:
        yield c


def test_answer_passes_every_gate_and_explains_each(conn):
    t = A.build(conn, GOOD, today="2026-12-09")
    assert t["verdict"] == "answer" and set(t["gates"]) == set(A.GATES)
    assert all(g["passed"] and g["why"] for g in t["gates"].values())
    kinds = [s["kind"] for s in t["steps"]]
    assert kinds == ["question", "route", "plan", "evidence", "covers", "badge", "receipt", "alignment", "verdict"]
    route = t["steps"][1]["data"]
    assert route["chosen"] == "good_law" and abs(sum(t["probabilities"].values()) - 1) < 1e-6
    badge = t["steps"][5]["data"]
    assert [r["criterion"] for r in badge["rubric"]] == ["support", "ontology", "reproduced", "freshness"]
    assert badge["score"] >= badge["pass_mark"]
    assert all(x["guard"]["ok"] for x in t["steps"][2]["data"]["queries"])


def test_wrong_draft_fails_the_badge_and_says_what_to_do(conn):
    t = A.build(conn, GOOD, draft="Williams v. Lara rests on § 151.052, amended in 2003.", today="2026-12-09")
    assert t["verdict"] == "check_this" and not t["gates"]["badge"]["passed"]
    assert t["say"].startswith("Check this.") and "query returned" in t["say"]


def test_unclear_asks_back_and_advice_is_out_of_scope(conn):
    assert A.build(conn, "what about it?")["verdict"] == "ask_back"
    assert A.build(conn, "should I sue my landlord?")["verdict"] == "out_of_scope"


def test_alignment_flags_a_slot_of_the_wrong_kind(conn):
    route = {"slots": {"statute": "opinion:cap:9488519"}}
    checks = A.align(conn, route, {"opinion:cap:9488519": ["Opinion"]}, [], [], [], [])
    assert checks and not checks[0]["ok"] and "Statute" in checks[0]["what"]


def test_link_rule_needs_provenance(conn):
    edge = {"a": "x:1", "type": "SAME_AS", "b": "x:2", "props": {"confidence": 0.9}}
    checks = A.align(conn, {"slots": {}}, {}, [], [edge], [], [])
    assert checks[0]["ok"] is False and "method" in checks[0]["why"]


def test_saved_on_session_toolcall_and_renders(conn):
    t = A.build(conn, GOOD, today="2026-12-09")
    out = A.save(conn, t, "test-trace")
    rows = A.load_saved(conn, "test-trace")
    assert out["steps"] == 9 and rows[0]["verdict"] == "answer" and len(rows[0]["steps"]) == 9
    sp = A.spec(t)
    assert sp["problems"] == [] and sp["root"] in sp["elements"]
