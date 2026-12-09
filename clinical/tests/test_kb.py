from pathlib import Path

import pytest
from conftest import build
from localguide.ingest import add_observation
from localguide.kb import GovernanceError, KnowledgeBase, RuleError, eval_rule

DEMO = Path(__file__).parents[1] / "content" / "demo_kb.yaml"


@pytest.fixture
def kb():
    store, guide, *_ = build()
    k = KnowledgeBase(store, guide.embedder)
    k.load(DEMO, author="dr_a")
    k.register_clinician("np_1", "nurse practitioner")
    return store, k


def approve_all(k, approver="dr_b"):
    for kind, cid in [("topic", "ckd_diabetes"), ("faq", "staging"), ("faq", "repeat_uacr"), ("cpm", "ckd_stage")]:
        k.transition(kind, cid, "in_review", by="dr_a")
        k.transition(kind, cid, "approved", by=approver)


def test_rule_language_is_closed():
    env = {"latest": lambda m: 25}
    assert eval_rule("latest('egfr') < 30 and not latest('egfr') < 10", env)
    for bad in ["__import__('os')", "latest('egfr').real", "open('x')", "[1][0]", "lambda: 1"]:
        with pytest.raises((RuleError, SyntaxError)):
            eval_rule(bad, env)


def test_drafts_are_invisible_until_approved(kb):
    _, k = kb
    assert k.ask("how is kidney disease staged")["answer"] is None
    assert k.topic("ckd_diabetes")["faqs"] == []


def test_two_person_rule_and_board_membership(kb):
    _, k = kb
    k.transition("faq", "staging", "in_review", by="dr_a")
    with pytest.raises(GovernanceError, match="two-person"):
        k.transition("faq", "staging", "approved", by="dr_a")  # author can't approve
    with pytest.raises(GovernanceError, match="not a member"):
        k.transition("faq", "staging", "approved", by="someone_else")
    k.transition("faq", "staging", "approved", by="dr_b")
    with pytest.raises(GovernanceError, match="cannot go"):
        k.transition("faq", "staging", "in_review", by="dr_a")  # approved -> draft first


def test_approved_content_is_locked_and_versioned(kb):
    store, k = kb
    approve_all(k)
    with pytest.raises(GovernanceError, match="approved"):
        k.load(DEMO, author="dr_a")
    k.transition("faq", "staging", "draft", by="dr_a", note="update for new guideline")
    assert "faq:staging" not in (k.ask("How is chronic kidney disease staged?").get("matched") or [])
    k._upsert("faq", "staging", {"question": "How is CKD staged?", "answer": "DEMO v2."}, author="dr_c")
    f = k.faq("staging")
    assert (f["version"], f["status"]) == (2, "draft")


def test_history_records_every_change(kb):
    store, k = kb
    approve_all(k)
    revs = store.q(
        "MATCH (:FAQ {id:'staging'})-[:HAS_REVISION]->(r:Revision) RETURN r.to_status AS s, r.by AS by "
        "ORDER BY r.at LIMIT 10"
    )
    assert [r["s"] for r in revs] == ["draft", "in_review", "approved"]
    assert revs[-1]["by"] == "dr_b"


def test_grounded_answer_cites_versions(kb):
    _, k = kb
    approve_all(k)
    r = k.ask("How is chronic kidney disease staged?", clinician="np_1")
    assert "[faq:staging v1]" in r["answer"] and r["references"] == ["kdigo2024"]
    assert (
        k.ask("best treatment for migraine in pregnancy")["answer"] is None
        or "migraine" not in k.ask("best treatment for migraine in pregnancy")["answer"]
    )


def test_topic_page_has_experts_faqs_cpms(kb):
    _, k = kb
    approve_all(k)
    t = k.topic("ckd_diabetes", clinician="np_1")
    assert [x["id"] for x in t["experts"]] == ["dr_a", "dr_b"]
    assert {f["id"] for f in t["faqs"]} == {"staging", "repeat_uacr"} and t["cpms"][0]["id"] == "ckd_stage"
    assert t["board"].startswith("Kidney content board")


def test_cpm_runs_against_patient_records(kb):
    store, k = kb
    approve_all(k)
    r = k.run_cpm("ckd_stage", "pat", clinician="np_1")  # fixture: eGFR 52, UACR 45
    assert r["status"] == "complete"
    assert [p["node"] for p in r["path"]] == ["start", "g_check", "a_check", "mid_a"]
    assert r["path"][1]["because"] == "eGFR 30 or above" and r["observations_used"]


def test_cpm_stops_and_names_missing_data(kb):
    store, k = kb
    approve_all(k)
    store.subject("new")
    r = k.run_cpm("ckd_stage", "new")
    assert r["status"] == "needs_input" and r["needs"] == "latest('egfr')"


def test_unapproved_cpm_refused_at_point_of_care(kb):
    _, k = kb
    with pytest.raises(GovernanceError):
        k.run_cpm("ckd_stage", "pat")


def test_export_cpm(kb):
    _, k = kb
    mer = k.export_cpm("ckd_stage", "mermaid")
    assert mer.startswith("flowchart TD") and 'g_check -->|"eGFR below 30"| severe' in mer


def test_critical_alerts(kb):
    store, k = kb
    assert k.check_critical("pat") == []  # potassium 5.1 in fixtures
    add_observation(store, "pat", "potassium", 6.3, "mmol/L", "2026-04-01")
    a = k.check_critical("pat")
    assert a[0]["value"] == 6.3 and a[0]["owner"].startswith("Kidney")


def test_portfolio_and_usage(kb):
    _, k = kb
    approve_all(k)
    k.ask("How is chronic kidney disease staged?", clinician="np_1")
    k.record_learning("np_1", "staging", "How do I stage CKD?", changed_practice=True)
    p = k.portfolio("np_1")
    assert p["count"] == 1 and p["changed_practice"] == 1
    assert any(u["kind"] == "FAQ" and u["role"] == "nurse practitioner" for u in k.usage())


def test_stale_review(kb):
    _, k = kb
    approve_all(k)
    assert k.stale(today="2099-01-01")[0]["id"] == "ckd_diabetes"
    assert k.stale() == []


def test_out_of_scope_question_is_refused(kb):
    _, k = kb
    approve_all(k)
    for kind, cid in [("faq", "risk_heatmap"), ("faq", "potassium_ace"), ("faq", "home_bp")]:
        k.transition(kind, cid, "in_review", by="dr_a")
        k.transition(kind, cid, "approved", by="dr_b")
    for q in ("What dose of amoxicillin for otitis media?", "How do I renew my passport?"):
        assert k.ask(q)["answer"] is None
    assert k.ask("Why is potassium watched after starting an ACE inhibitor or ARB?")["matched"] == ["faq:potassium_ace"]
