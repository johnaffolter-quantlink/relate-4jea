import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).parents[1] / "examples"))
from cohort import generate  # noqa: E402
from localguide.live import snapshot  # noqa: E402
from localguide.reasoning import RuleBase  # noqa: E402

ROOT = Path(__file__).parents[1]
RB = RuleBase.from_dict(yaml.safe_load((ROOT / "localguide/ontology/rules.yaml").read_text()))
PACK = yaml.safe_load((ROOT / "localguide/packs/health.yaml").read_text())
G = generate()


def cards(i, asof="2026-10-31"):
    p = G["patients"][i]
    p.setdefault("shared", [])
    p.setdefault("cpms", [])
    return {c["id"] for c in snapshot(p, asof, RB)["cards"] if c["verdict"] == "review"}


def test_causal_graph_is_acyclic_and_closed():
    ids = {m["id"] for m in PACK["measures"]} | {f["id"] for f in PACK["factors"]}
    g = {}
    for e in PACK["causal"]:
        assert e["from"] in ids and e["to"] in ids
        g.setdefault(e["from"], []).append(e["to"])
    state = {}

    def dfs(u):
        state[u] = 1
        for v in g.get(u, []):
            assert state.get(v) != 1, f"cycle through {u}->{v}"
            if v not in state:
                dfs(v)
        state[u] = 2

    for u in list(g):
        if u not in state:
            dfs(u)


def test_every_measure_has_a_system_and_kind():
    kinds = {"biochemical", "biophysical", "behavioral", "dietary"}
    assert all(m.get("system") in PACK["systems"] and m.get("kind") in kinds for m in PACK["measures"])


def test_drug_nutrient_and_methylation_flags():
    assert {"b12_metformin", "b12_functional", "methylation"} <= cards(0)


def test_methylfolate_resolves_genetic_methylation_flag():
    assert "methylation_genetic" in cards(1, "2024-10-09")
    assert "methylation_genetic" not in cards(1)


def test_ckd_systems_flags():
    assert {"ckd_mbd", "prolactin_high", "nsaid_ace", "potassium_diet", "arterial_stiffness"} <= cards(2)


def test_lab_reports_are_detailed_and_consistent():
    p = G["patients"][0]
    lab = [o for o in p["observations"] if o.get("accession")]
    assert all(o["panel"] and o["specimen"] and "time" in o for o in lab)
    d = lab[0]["date"]
    v = {o["measure"]: o["value"] for o in lab if o["date"] == d}
    assert abs(v["total_chol"] - (v["ldl"] + v["hdl"] + v["triglycerides"] / 5)) <= 1.5
    assert abs(v["uacr"] - v["urine_albumin"] / v["urine_creatinine"] * 100) <= 1
