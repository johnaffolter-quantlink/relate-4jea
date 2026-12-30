"""Reading eligibility limits out of free text, and scoring them against real patients.

Every case in the first test is one this extractor got wrong at some point. They are kept as the record of
what the earlier versions did: an age cap of 75 taken from a line about pregnancy, a neutrophil floor taken
from a performance-status line, a cap of 50 on a trial that admitted people up to 75, and a cap read off an
exclusion rather than an admission.
"""

import pytest

el = pytest.importorskip("localguide.research.eligibility", reason="the research extra is not installed")


def trial(text, max_age=None):
    return {
        "protocolSection": {
            "identificationModule": {"nctId": "NCT0", "briefTitle": "t"},
            "eligibilityModule": {"eligibilityCriteria": text, **({"maximumAge": max_age} if max_age else {})},
        }
    }


@pytest.mark.parametrize(
    "text,want",
    [
        # performance status, in each of the ways it is written
        ("* ECOG performance status (PS) 0, 1, or 2", {"ecog_max": 2}),
        ("* ECOG performance status 0-2", {"ecog_max": 2}),
        ("* ECOG performance status of less than or equal to 2", {"ecog_max": 2}),
        ("* Patients must have an ECOG < 3.", {"ecog_max": 2}),
        ("* ECOG 0-2, and survival is expected to be greater than 3 months", {"ecog_max": 2}),
        ("Exclusion Criteria:\n* Performance status (WHO) >= 3", {}),  # a floor for refusal, not a ceiling
        ("* Karnofsky performance status >= 60%", {}),  # a scale this does not convert
        # the patient, not somebody else
        ("* Positive pregnancy test for women of childbearing age 75", {}),
        ("* Donor must have ECOG performance status of 2 or less.", {}),
        # a number has to belong to the criterion beside it
        ("* Absolute neutrophil count (ANC) >= 1000/mm^3", {"anc_min": 1.0}),
        ("* Platelet count >= 75,000/mm^3", {"plt_min": 75.0}),
        (
            "* Alanine aminotransferase <=3 x normal; bilirubin normal; creatinine clearance >= 60 mL/min",
            {"egfr_min": 60.0},
        ),
        # kidney function given as a choice is one criterion, not two
        ("* Creatinine =< 1.5 x ULN or calculated creatinine clearance >= 30 mL/min", {"egfr_min": 30.0}),
        ("* Serum creatinine <1.5X upper limit of normal.", {"creat_max": 1.5}),
    ],
)
def test_one_line_at_a_time(text, want):
    assert el.thresholds(text) == pytest.approx(want)


def test_the_age_ceiling_is_the_highest_subgroup_not_the_lowest():
    """A criteria list often carves out subgroups. Taking the strictest turned a trial that admitted people
    up to 75 into one that stopped at 50."""
    text = (
        "* Patients < 50 years of age with myeloma at high risk of toxicity\n"
        "* Patients < 75 years of age with other malignant disease\n"
    )
    assert el.thresholds(text)["age_cap"] == 75.0


def test_the_registry_field_wins_over_the_prose():
    assert el.thresholds_for(trial("* Age >17 years", max_age="70 Years"))["age_cap"] == 70.0
    # and when the registry says there is no usable cap, prose does not get to invent one
    assert "age_cap" not in el.thresholds_for(trial("* Aged 18 to 75 years", max_age="120 Years"))


def test_a_patient_nothing_can_be_checked_against_is_not_counted_either_way():
    p = {"age": None, "egfr": None, "creat": None, "ecog": None, "plt": None, "anc": None}
    assert el.excludes(p, {"age_cap": 65}) is None
    assert el.excludes({**p, "age": 70}, {"age_cap": 65}) is True
    assert el.excludes({**p, "age": 60}, {"age_cap": 65}) is False
    assert el.excludes({**p, "ecog": 1}, {"age_cap": 65, "ecog_max": 2}) is False  # age unknown, ECOG passes


def test_scoring_counts_each_side_against_the_patients_it_could_check():
    people = [{"age": a, "egfr": 90, "creat": 1.0, "ecog": 0, "plt": 200, "anc": 2.0} for a in range(40, 90)]
    ts = [
        trial("* Age <= 65 years\n* ECOG performance status 0-2"),
        trial("* Age <= 80 years\n* ECOG performance status 0-2"),
    ]
    r = el.score(ts, people, min_checked=10, min_trials=2)
    assert len(r["trials"]) == 2
    shares = sorted(t["excluded_share"] for t in r["trials"])
    assert shares[0] == pytest.approx(9 / 50) and shares[1] == pytest.approx(24 / 50)
    # a 45-year-old is turned away by neither; an 85-year-old by both
    assert r["turned_away_share"][5] == 0.0 and r["turned_away_share"][-1] == 1.0


def test_a_trial_declaring_too_little_is_left_out_rather_than_scored_as_open():
    people = [{"age": 70, "egfr": 90, "creat": 1.0, "ecog": 0, "plt": 200, "anc": 2.0}] * 400
    assert el.score([trial("* Able to give consent")], people)["trials"] == []
    assert el.score([trial("* Age <= 65 years")], people)["trials"] == []  # one limit is not enough
