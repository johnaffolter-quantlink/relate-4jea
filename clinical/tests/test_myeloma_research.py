"""Grounding: every number an evidence record shows has a sourced claim; population match; validation."""

import re
import sys
from pathlib import Path

import pytest
import yaml
from localguide.evidence import latest_values, match

ROOT = Path(__file__).parents[1]
PACK = yaml.safe_load((ROOT / "localguide/packs/myeloma.yaml").read_text())
CLAIMS = yaml.safe_load((ROOT / "localguide/packs/claims/myeloma.yaml").read_text())["claims"]
sys.path.insert(0, str(ROOT / "examples"))
from myeloma import generate  # noqa: E402

NUM = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)(?![\w.])")
SKIP = re.compile(r"IFM 2009|NCT\d+|1e-\d|[A-Z]{2,}\d+-?\d*|MonumenTAL-\d|IFM\d{4}-\d+|e\d{3}-\d{3}")


def numbers(text: str) -> set[float]:
    return {float(x) for x in NUM.findall(SKIP.sub(" ", text))}


@pytest.mark.parametrize("ev", PACK["evidence"], ids=lambda e: e["id"])
def test_every_number_in_an_evidence_record_is_a_sourced_claim(ev):
    shown = " ".join(str(ev.get(k, "")) for k in ("comparison", "outcome", "follow_up", "indication", "citation"))
    shown += " " + " ".join(ev.get("nuances", []))
    have = {float(v) for c in CLAIMS if c["evidence"] == ev["id"] for v in c["values"]}
    missing = sorted(numbers(shown) - have)
    assert not missing, f"{ev['id']}: numbers with no claim: {missing}"


def test_claims_have_sources_and_dates():
    for c in CLAIMS:
        assert c["source"].startswith("https://") and str(c["checked"]) and c["status"] in ("confirmed", "conflict")
        if c["status"] == "conflict":
            assert c.get("note")


def test_population_match_flags_who_a_trial_does_not_describe():
    p = next(x for x in generate()["patients"] if x["id"] == "m4")
    asof = "2026-01-15"
    lv = latest_values(p, asof)
    det = next(e for e in PACK["evidence"] if e["id"] == "determination")
    r = match(det, {"mm_dx(MM)", "mm_line(1)"}, lv, p, asof)
    st = {row["label"]: row["status"] for row in r["rows"]}
    assert st["age 18 to 65"] == "not met" and r["verdict"] == "outside"  # 67 at that date
    aq = next(e for e in PACK["evidence"] if e["id"] == "aquila")
    r = match(aq, {"mm_dx(MM)"}, lv, p, asof)
    assert r["verdict"] == "outside" and any(x["status"] == "unknown" for x in r["rows"])


def test_mgus_validation_on_real_data():
    rda = Path("/home/claude/mm_raw/cancer.rda")
    if not rda.exists():
        pytest.skip("survival-package data not downloaded")
    pytest.importorskip("pyreadr")
    pytest.importorskip("lifelines")
    import validate_mgus

    r = validate_mgus.main(str(rda))
    assert r["cut_g_dl"] == 1.5 and r["check"]["holds"]
    lo, hi = r["groups"]["below"]["cif_20y"], r["groups"]["at_or_above"]["cif_20y"]
    assert hi[1][0] > lo[1][1]  # confidence intervals do not overlap


def test_therapy_classes_take_the_newest_modality_first():
    from localguide.research.analyze import classify

    t = {"interventions": ["Ciltacabtagene autoleucel", "Lenalidomide"], "title": ""}
    assert classify(t) == ("CAR-T", "BCMA")
    assert classify({"interventions": ["Talquetamab", "Daratumumab"], "title": ""}) == ("Bispecific", "GPRC5D")
    assert classify({"interventions": ["Bortezomib"], "title": ""})[0] == "Older backbone"


def test_hypothesis_seal_is_fixed_before_results():
    """The seal covers only the written questions; changing a question changes it, results never do."""
    pytest.importorskip("scipy")
    from localguide.research.analyze import hypotheses

    a = hypotheses([], [], {})
    b = hypotheses([], [], {(0, 0): 5})
    assert a["sealed_sha256"] == b["sealed_sha256"] == "28d5211155434892" + a["sealed_sha256"][16:]


def test_no_personal_details_from_the_attached_notes():
    """Personal details from notes the user shared stay out of the build. The terms are stored only as hashes so the
    test itself does not leak them; every word of every source and generated file is checked against them."""
    import hashlib

    banned = ["1f9fbd028c61b506", "5abdab406bbd4909", "7749f91650a1de13", "898fa2c627354c20"]
    hits = []
    for f in [
        *ROOT.joinpath("localguide").rglob("*"),
        *ROOT.joinpath("examples").rglob("*"),
        *ROOT.joinpath("tests").rglob("*.py"),
    ]:
        if not f.is_file() or f.suffix not in (".py", ".yaml", ".json", ".html", ".md"):
            continue
        for w in set(re.findall(r"[a-z0-9-]+", f.read_text(errors="ignore").lower())):
            if hashlib.sha256(w.encode()).hexdigest()[:16] in banned:
                hits.append((str(f.relative_to(ROOT)), w))
    assert not hits, hits


def test_review_layers_tag_grade_and_extract_with_spans():
    from localguide.research.review import efficacy, grade, n_patients, tag

    t = (
        "A randomized, double-blind, phase 3 trial in 569 patients with relapsed myeloma. Daratumumab improved "
        "progression-free survival (hazard ratio 0.37; 95% CI 0.27-0.52) and overall survival (HR 0.63, 95% CI "
        "0.42 to 0.95). Overall response rate was 93% vs 76%."
    )
    tg = tag(t)
    assert {"daratumumab", "randomized", "double_blind", "phase3", "RRMM", "PFS", "OS"} <= set(tg)
    assert "double-blind" in tg["double_blind"]["span"]
    ef = efficacy(t)
    hrs = {(e["endpoint"], e["value"]) for e in ef if e["kind"] == "HR"}
    assert hrs == {("PFS", 0.37), ("OS", 0.63)} and all(e["significant"] for e in ef if e["kind"] == "HR")
    assert any(e["kind"] == "rate" and e["value"] == 93 for e in ef)
    assert n_patients(t) == 569
    g, score, why = grade(tg, ef, 569, {})
    assert g == "A" and score == 6.5 and why[0].startswith("randomized phase 3")
    g2, _, _ = grade(tag("We report a case of a patient with plasmacytoma."), [], None, {})
    assert g2 == "E"


def test_commpass_units_and_egfr():
    from localguide.research.commpass import UNITS, egfr_ckd_epi_2021

    assert abs(8.0 * UNITS["Hemoglobin"][1] - 12.9) < 0.1  # 8.0 mmol/L is about 12.9 g/dL
    assert abs(88.42 * UNITS["Creatinine"][1] - 1.0) < 1e-6
    assert abs(2.5 * UNITS["Calcium"][1] - 10.02) < 0.01
    assert 90 < egfr_ckd_epi_2021(0.9, 50, False) < 105  # CKD-EPI 2021 reference range for this input


def test_trial_names_need_trial_context_and_skip_ordinary_terms():
    from localguide.research.review import ENT, RX

    assert "MGUS" in {k for k in ENT} and RX["MGUS"].search("MGUS patients")  # an entity, so never a trial acronym
