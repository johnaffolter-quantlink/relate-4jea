import pytest
from conftest import build
from localguide.causal import CausalGraph, NotADag, estimate_effect
from localguide.ingest import add_observation


@pytest.fixture
def health():
    store, guide, sid, _ = build()
    return store, CausalGraph.from_store(store, "health")


def test_d_separation_chain_and_collider():
    chain = CausalGraph([("a", "b", 1), ("b", "c", 1)])
    assert not chain.d_separated({"a"}, {"c"}, set())
    assert chain.d_separated({"a"}, {"c"}, {"b"})
    collider = CausalGraph([("a", "c", 1), ("b", "c", 1)])
    assert collider.d_separated({"a"}, {"b"}, set())
    assert not collider.d_separated({"a"}, {"b"}, {"c"})  # conditioning on a collider opens the path


def test_cycle_rejected():
    with pytest.raises(NotADag):
        CausalGraph([("a", "b", 1), ("b", "a", 1)]).check_acyclic()


def test_bp_to_kidney_identification(health):
    _, g = health
    r = g.identify("sbp", "egfr")
    # metformin opens a back door: metformin -> B12 -> homocysteine -> stiffness -> sbp, and metformin -> hba1c -> egfr
    assert r["confounders"] == ["activity", "age", "metformin"]
    assert r["unobserved_confounders"] == ["activity"]
    # activity is unobserved, so its back-door path must be blocked at hba1c, which also blocks metformin's
    assert r["adjustment_sets"] == [["age", "hba1c"]]
    assert r["identifiable_by_backdoor"]


def test_mediators(health):
    _, g = health
    assert g.mediators("ace_arb", "egfr") == {"sbp"}
    assert g.mediators("sbp", "egfr") == set()


def test_signed_paths_in_cypher(health):
    store, _ = health
    paths = store.causal_paths("ace_arb", "egfr")
    assert [p["path"] for p in paths] == [["ace_arb", "sbp", "egfr"]]
    assert paths[0]["sign"] == 1  # lowers BP, which lowers a cause of eGFR decline


def test_what_moves_flags_mixed_direction(health):
    store, _ = health
    k = next(d for d in store.downstream("ace_arb") if d["id"] == "potassium")
    assert sorted(k["signs"]) == [-1, 1]  # direct rise vs. via better kidney function


def _series(store, measure, start_month, values, unit):
    for i, v in enumerate(values):
        y, m = divmod(start_month + i - 1, 12)
        add_observation(store, "pat", measure, v, unit, f"{2025 + y}-{m + 1:02d}-15")


def test_effect_segmented_regression_and_confounder(health):
    store, g = health
    _series(store, "sbp", 1, [150, 151, 149, 150, 151, 150, 140, 141, 139, 140, 141, 140], "mmHg")
    ev = store.add_event("pat", "health", "start", "Started an ACE inhibitor", "2025-07-01", factor="ace_arb")
    store.add_event("pat", "health", "start", "Started a low-sodium diet", "2025-07-03", factor="sodium_intake")
    r = estimate_effect(store, "pat", ev, "sbp", g)
    assert r["design"].startswith("segmented")
    assert r["estimate"] == pytest.approx(-10, abs=1.0)
    assert r["evidence"] == "moderate"
    assert any("low-sodium" in t for t in r["threats"])  # the DAG says diet also moves blood pressure


def test_effect_few_points_is_low_evidence(health):
    store, g = health
    ev = store.add_event("pat", "health", "start", "Started an SGLT2 inhibitor", "2026-01-01", factor="sglt2i")
    r = estimate_effect(store, "pat", ev, "hba1c", g)
    assert r["design"].startswith("difference of means") and r["evidence"] == "low"
    assert r["estimate"] == pytest.approx(-0.9)


def test_effect_flags_missing_causal_path(health):
    store, g = health
    ev = store.add_event("pat", "health", "start", "Started a statin", "2026-01-01", factor="statin")
    r = estimate_effect(store, "pat", ev, "hba1c", g)
    assert any("no path from statin" in t for t in r["threats"])


def test_unknown_factor_rejected(health):
    store, _ = health
    with pytest.raises(KeyError):
        store.add_event("pat", "health", "start", "x", "2026-01-01", factor="not-a-factor")
