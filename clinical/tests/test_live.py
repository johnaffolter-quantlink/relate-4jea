import json
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).parents[1] / "examples"))
from cohort import generate  # noqa: E402
from localguide.live import facts_from_records, run_json, snapshot  # noqa: E402
from localguide.reasoning import RuleBase  # noqa: E402

RULES = yaml.safe_load((Path(__file__).parents[1] / "localguide/ontology/rules.yaml").read_text())


def patient(i=0):
    p = generate()["patients"][i]
    p["shared"], p["cpms"] = (["egfr", "uacr", "potassium", "creatinine", "sbp", "dbp", "ldl"] if i == 0 else []), []
    return p


def test_facts_respect_asof_and_build_trends():
    p = patient()
    facts, src = facts_from_records(p["observations"], p["events"], p["shared"], "2024-04-10")
    assert all(not f[0] == "med" or f[1] in ("metformin", "statin") for f in facts)  # ACE starts 2024-06-15
    assert any(f[0] == "delta" and f[1] == "egfr" for f in facts)
    assert all(o for f, ids in src.items() for o in ids)


def test_snapshot_is_deterministic_and_checked():
    p, rb = patient(), RuleBase.from_dict(RULES)
    a, b = snapshot(p, "2026-10-31", rb), snapshot(p, "2026-10-31", rb)
    assert a["head"] == b["head"] and a["proofs_checked"] > 10 and a["deterministic"]
    assert {c["verdict"] for c in a["cards"]} <= {"review", "decided", "unavailable"}


def test_cards_explain_in_plain_language():
    s = snapshot(patient(), "2026-10-31", RuleBase.from_dict(RULES), {"egfr": "eGFR"})
    k = next(c for c in s["cards"] if c["id"] == "potassium_with_ace")
    assert k["because"][0].startswith("Potassium ") and "ACE inhibitor" in k["because"][0]
    assert all(e.startswith(("obs:", "event:")) for e in k["evidence"])


def test_whatif_changes_conclusions_and_head():
    p, rb = patient(), RuleBase.from_dict(RULES)
    base = snapshot(p, "2026-10-31", rb)
    alt = snapshot(p, "2026-10-31", rb, overrides=[{"id": "w1", "measure": "egfr", "value": 25, "date": "2026-10-31"}])
    assert alt["head"] != base["head"]
    assert any(c["fact"] == "egfr_cat(G4)" for c in alt["conclusions"])
    assert any(c["id"] == "risk_very_high" for c in alt["cards"])


def test_missing_data_gives_unavailable_card():
    p = patient()
    p["observations"] = [o for o in p["observations"] if o["measure"] != "uacr"]
    s = snapshot(p, "2026-10-31", RuleBase.from_dict(RULES))
    assert any(c["verdict"] == "unavailable" and "UACR" in c["because"][0] for c in s["cards"])


def test_browser_entry_point_matches():
    p, rb = patient(), RuleBase.from_dict(RULES)
    out = json.loads(run_json(json.dumps({"rules": RULES, "patient": p, "asof": "2026-10-31"})))
    assert out["head"] == snapshot(p, "2026-10-31", rb)["head"] and out["spans"]
