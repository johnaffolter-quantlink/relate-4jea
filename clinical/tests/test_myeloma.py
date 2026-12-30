"""Plasma-cell disorder rules: partitions, diagnosis, anemia attribution, staging, risk, response versions."""

import sys
from pathlib import Path

import pytest
import yaml
from localguide.db import GraphStore
from localguide.live import facts_from_records, snapshot
from localguide.reasoning import RuleBase, check_partition, evaluate, partitions, to_int

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT / "examples"))
from myeloma import PACK, generate  # noqa: E402

RB = RuleBase.from_files(
    yaml.safe_load((ROOT / "localguide/ontology/rules.yaml").read_text()),
    yaml.safe_load((ROOT / "localguide/ontology/rules_myeloma.yaml").read_text()),
)
COHORT = {p["id"]: p for p in generate()["patients"]}
LABELS = {m["id"]: m["label"] for m in PACK["measures"]}


def facts(p, asof):
    s = snapshot(COHORT[p], asof, RB, LABELS, trace=False)
    return {c["fact"] for c in s["conclusions"]}, {c["id"] for c in s["cards"]}


def test_generated_yaml_is_current():
    import importlib.util

    spec = importlib.util.spec_from_file_location("gen", ROOT / "localguide/ontology/gen_myeloma.py")
    gen = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gen)
    assert yaml.safe_load((ROOT / "localguide/ontology/rules_myeloma.yaml").read_text()) == gen.build()


def test_every_partition_is_exhaustive_and_exclusive():
    res = [check_partition(g) for g in partitions(RB)]
    names = {r["key"][1] for r in res if r.get("kind") == "multi"}
    assert {
        "mm_mde",
        "mm_dx",
        "mm_resp_2016",
        "mm_resp_2026",
        "mm_r2iss",
        "mm_ims",
        "mm_smm_risk",
        "mm_mgus_risk",
        "mm_riss",
        "mm_iss",
        "mm_pd",
        "mm_anemia",
    } <= names
    bad = [r for r in res if not (r["exhaustive"] and r["exclusive"])]
    assert not bad, bad


def test_r2iss_covers_all_48_combinations():
    g = next(g for g in partitions(RB) if g.get("key") == ("multi", "mm_r2iss"))
    assert len(g["rules"]) == 48


def test_course_mgus_low_risk():
    f, cards = facts("m1", "2026-10-31")
    assert {"mm_dx(MGUS)", "mm_mgus_risk(low)"} <= f and "mm_dx_mgus" in cards


def test_anemia_is_held_until_attributed():
    f, cards = facts("m2", "2026-04-15")  # hemoglobin under 10, nothing on record about its cause
    assert not any(x.startswith("mm_dx(") for x in f) and "missing_mm_dx" in cards
    f, cards = facts("m2", "2026-05-15")  # reviewer note: attribution pending
    assert "mm_dx(pending)" in f and {"mm_dx_pending", "mm_anemia_attr"} <= cards
    f, cards = facts("m2", "2026-07-01")  # attributed to the plasma-cell disorder, lytic lesions found
    assert "mm_dx(MM)" in f and "mm_dx_pending" not in cards


def test_anemia_from_another_cause_does_not_count():
    base = [
        ("dx", m, to_int(v))
        for m, v in {
            "mspike": 2.0,
            "bmpc": 15,
            "plasmacytoma": 0,
            "calcium": 9,
            "creatinine": 1,
            "crcl": 80,
            "hgb": 8.5,
            "anemia_attr": 2,
            "lytic_lesions": 0,
            "flc_ratio": 5,
            "flc_involved": 40,
            "mri_focal": 0,
        }.items()
    ]
    out = evaluate(RB, base)
    assert ("mm_anemia", 0) in out and ("mm_dx", "SMM") in out


def test_smoldering_high_risk_then_myeloma():
    f, _ = facts("m2", "2025-01-15")
    assert {"mm_dx(SMM)", "mm_smm_risk(high)"} <= f


def test_staging_standard_and_high_risk():
    f, _ = facts("m3", "2024-02-15")
    assert {"mm_iss(1)", "mm_riss(1)", "mm_r2iss(1)", "mm_ims(standard)"} <= f
    f, cards = facts("m4", "2024-01-15")
    assert {"mm_iss(3)", "mm_riss(3)", "mm_r2iss(4)", "mm_ims(high)"} <= f
    assert {"mm_ims_high", "mm_r2iss4", "mm_riss3"} <= cards


def test_diagnosis_is_not_rewritten_by_treatment():
    f, _ = facts("m3", "2026-10-31")  # marrow 1% after treatment; diagnosis still read at diagnosis
    assert "mm_dx(MM)" in f


def test_response_versions_differ_only_where_they_should():
    f, cards = facts("m3", "2024-04-15")  # about 29% reduction
    assert {"mm_resp_2016(MR)", "mm_resp_2026(SD)"} <= f and "mm_criteria_diff" in cards
    f, cards = facts("m3", "2025-01-10")
    assert {"mm_resp_2016(CR_MRDneg)", "mm_resp_2026(CR_MRDneg)"} <= f and "mm_mrd_neg" in cards


def test_progression_then_new_baseline_on_line_two():
    f, cards = facts("m4", "2025-03-15")
    assert "mm_resp_2016(PD)" in f and "mm_progression" in cards
    f, _ = facts("m4", "2026-10-31")
    assert "mm_resp_2016(VGPR)" in f  # measured from the value before line 2, not the original baseline


def test_track_fact_reads_baseline_nadir_and_rise():
    p = COHORT["m4"]
    base, src = facts_from_records(p["observations"], p["events"], [], "2025-03-15")
    tr = next(x for x in base if x[0] == "mm_track" and x[1] == "mspike")
    b, n, _red, q, a = (v / 1000 for v in tr[2:])
    assert b == 4.2 and n == pytest.approx(0.6, abs=0.01) and a >= 0.5 and q >= 25
    assert len(src[tr]) == 3  # baseline, nadir and latest observations


def test_ckd_records_get_no_myeloma_facts():
    obs = [{"id": 1, "measure": "egfr", "value": 50, "date": "2026-01-01"}]
    base, _ = facts_from_records(obs, [], [], "2026-02-01")
    assert not [f for f in base if f[0] in ("dx", "dx_ranged", "mm_track", "mm_line")]


def test_lean_export_includes_myeloma_partitions():
    s = snapshot(COHORT["m3"], "2025-01-10", RB, LABELS, lean=True, trace=False)
    assert "theorem exhaustive_mm_resp_2016" in s["lean"] and "theorem exhaustive_mm_dx" in s["lean"]
    assert "exhaustive_mm_r2iss" not in s["lean"]  # 48 rules: checked exactly in Python, not exported pairwise


def test_pack_loads_without_overwriting_shared_measures():
    s = GraphStore(":memory:")
    s.load_packs()
    assert s.one("MATCH (m:Measure {id:'hgb'}) RETURN m.domain AS d")["d"] == "health"
    doms = {r["d"] for r in s.q("MATCH (:Measure {id:'hgb'})-[:IN_DOMAIN]->(d:Domain) RETURN d.id AS d")}
    assert doms == {"health", "myeloma"}


def test_evidence_records_are_not_rules():
    rule_heads = {r.head[0] for r in RB.rules}
    for e in PACK["evidence"]:
        assert e["id"] not in rule_heads
        assert {"population", "comparison", "outcome", "follow_up", "citation"} <= set(e)


def test_sufficient_conditions_never_disagree_with_the_full_rules():
    """A sufficient condition fires on part of a record. Whenever it does, the full rules on the whole record
    must reach the same diagnosis. This check removed a rule that read 'no M-protein and under 10% plasma
    cells means no disorder': a plasmacytoma or light-chain disease makes it false."""
    import random

    grid = {
        "mspike": [0, 0.5, 2, 3.5],
        "bmpc": [0, 5, 15, 45, 70],
        "plasmacytoma": [0, 1],
        "calcium": [9, 11.5],
        "creatinine": [1, 2.5],
        "crcl": [80, 30],
        "hgb": [12, 9],
        "anemia_attr": [0, 1, 2],
        "lytic_lesions": [0, 2],
        "flc_ratio": [5, 150],
        "flc_involved": [20, 150],
        "mri_focal": [0, 2],
    }
    rnd = random.Random(7)
    keys = list(grid)
    fired = 0
    for _ in range(1500):
        vals = {k: rnd.choice(grid[k]) for k in keys}
        full = {f[0]: f[1] for f in evaluate(RB, [("dx", k, to_int(v)) for k, v in vals.items()]) if f[0] == "mm_dx"}
        sub = [("dx", k, to_int(vals[k])) for k in rnd.sample(keys, rnd.randint(2, len(keys)))]
        early = [f[1] for f in evaluate(RB, sub) if f[0] == "mm_dx_early"]
        if early:
            fired += 1
            assert early[0] == full.get("mm_dx"), (early, full, vals)
    assert fired > 200, "the sufficient conditions never fired, so this proved nothing"


def test_sufficient_conditions_only_ever_conclude_myeloma():
    heads = {r.head[1] for r in RB.rules if r.head[0] == "mm_dx_early"}
    assert heads == {"MM"}  # they say when the answer is fixed, never when there is nothing there
