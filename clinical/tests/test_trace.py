from pathlib import Path

from conftest import build
from localguide.kb import GovernanceError, KnowledgeBase
from localguide.ontology import Upper
from localguide.reasoning import decide
from localguide.trace import Tracer, span

DEMO = Path(__file__).parents[1] / "content" / "demo_kb.yaml"


def traced_run():
    tr = Tracer("t1")
    with tr.active():
        store, guide, *_ = build()
        kb = KnowledgeBase(store, guide.embedder)
        kb.load(DEMO, author="dr_a")
        kb.transition("cpm", "ckd_stage", "in_review", by="dr_a")
        try:
            kb.transition("cpm", "ckd_stage", "approved", by="dr_a")
        except GovernanceError:
            pass
        kb.transition("cpm", "ckd_stage", "approved", by="dr_b")
        kb.run_cpm("ckd_stage", "pat")
        decide(store, "pat", kb, cpms=["ckd_stage"])
    return tr, store


def test_no_tracer_is_noop():
    with span("x", "y") as s:
        s["attrs"] = {"a": 1}  # must not fail without a tracer


def test_spans_nest_and_time():
    tr, _ = traced_run()
    by = {s["id"]: s for s in tr.spans}
    assert all(s["t1"] is not None and s["t1"] >= s["t0"] for s in tr.spans)
    for s in tr.spans:
        if s["parent"]:
            p = by[s["parent"]]
            assert p["t0"] <= s["t0"] and s["t1"] <= p["t1"]  # children inside parents


def test_refusal_and_steps_are_recorded():
    tr, _ = traced_run()
    gov = [s for s in tr.spans if s["kind"] == "governance"]
    assert [s["status"] for s in gov] == ["ok", "refused", "ok"]
    checks = [s for s in tr.spans if s["kind"] == "governance.check" and s["status"] == "failed"]
    assert checks and "two-person" in checks[0]["name"]
    steps = [s["name"] for s in tr.spans if s["kind"] == "cpm.step"]
    assert steps == ["start → g_check", "g_check → a_check", "a_check → mid_a"]


def test_rule_firings_link_evidence_to_conclusions():
    tr, _ = traced_run()
    fire = {s["name"]: s for s in tr.spans if s["kind"] == "rule.fire"}
    st = fire["ckd_stage(G3a, A2)"]
    assert "fact:egfr_cat(G3a)" in st["uses"] and st["produces"] == ["fact:ckd_stage(G3a, A2)"]
    g = fire["egfr_cat(G3a)"]
    assert any(x.startswith("V=52 >= 45") for x in g["attrs"]["guards"])
    base = [s for s in tr.spans if s["kind"] == "fact.base" and s["name"] == "latest(egfr, 52)"]
    assert base[0]["uses"][0].startswith("obs:")
    assert sum(s["kind"] == "proof.ok" for s in tr.spans) == len(fire)


def test_code_locations_point_into_the_repo():
    tr, _ = traced_run()
    assert all(s["code"].startswith(("localguide/", "tests/")) for s in tr.spans if s["code"])
    assert any(s["code"].startswith("localguide/reasoning.py") for s in tr.spans)


def test_spans_persist_in_graph_and_ontology_holds():
    tr, store = traced_run()
    n = tr.persist(store)
    assert store.one("MATCH (s:Span) RETURN count(s) AS n")["n"] == n
    assert store.one("MATCH (:Span)-[r:USED]->(:Observation) RETURN count(r) AS n")["n"] > 0
    v = Upper().validate(store)
    assert v["ok"], v
