"""The contract a model's proposals must pass before the rules see them."""

import re

from localguide.research.llm_guard import Checked, Proposal, to_facts, verify

TEXT = (
    "In this randomized phase 3 trial, daratumumab improved progression-free survival. "
    "The serum M-protein was 3.4 g/dL and hemoglobin was 9.1 g/dL at baseline."
)
ENTS = {
    "daratumumab": re.compile(r"daratumumab", re.I),
    "randomized": re.compile(r"randomi[sz]ed", re.I),
    "bortezomib": re.compile(r"bortezomib", re.I),
}
MEAS = {"mspike": (0, 15), "hgb": (2, 25)}


def ok(p, text=TEXT):
    return verify(text, [p], ENTS, MEAS)


def test_a_grounded_tag_passes():
    r = ok(Proposal("tag", "daratumumab", span="daratumumab improved progression-free survival"))
    assert r.counts() == {"accepted": 1, "rejected": 0, "reasons": {}}


def test_an_invented_quote_is_refused():
    r = ok(Proposal("tag", "daratumumab", span="daratumumab cured every patient"))
    assert r.rejected[0]["reason"] == "span not in source"


def test_a_quote_that_does_not_support_the_tag_is_refused():
    r = ok(Proposal("tag", "bortezomib", span="daratumumab improved progression-free survival"))
    assert r.rejected[0]["reason"] == "span does not support the tag"


def test_an_unknown_tag_is_refused():
    assert ok(Proposal("tag", "cures_cancer", span="randomized phase 3")).rejected[0]["reason"] == "unknown tag"


def test_a_number_must_be_in_the_quote():
    assert ok(Proposal("measure", "mspike", 3.4, span="M-protein was 3.4 g/dL")).counts()["accepted"] == 1
    assert (
        ok(Proposal("measure", "mspike", 4.2, span="M-protein was 3.4 g/dL")).rejected[0]["reason"]
        == "number not in the span"
    )


def test_an_impossible_value_is_refused():
    r = verify(TEXT + " 99.0", [Proposal("measure", "hgb", 99.0, span="hemoglobin was 9.1 g/dL")], ENTS, MEAS)
    assert r.rejected[0]["reason"] == "number not in the span"
    r2 = verify("hgb 99.0", [Proposal("measure", "hgb", 99.0, span="hgb 99.0")], ENTS, MEAS)
    assert r2.rejected[0]["reason"] == "outside the plausible range"


def test_two_answers_to_the_same_question_are_refused():
    t = "M-protein was 3.4 g/dL, or 2.1 g/dL on repeat"
    r = verify(t, [Proposal("measure", "mspike", 3.4, span=t), Proposal("measure", "mspike", 2.1, span=t)], ENTS, MEAS)
    assert len(r.accepted) == 1 and r.rejected[0]["reason"] == "contradicts an earlier proposal"


def test_a_proposal_with_no_quote_is_refused():
    assert ok(Proposal("tag", "daratumumab")).rejected[0]["reason"] == "no span"


def test_accepted_measures_become_engine_facts_at_the_engine_scale():
    r = ok(Proposal("measure", "mspike", 3.4, span="M-protein was 3.4 g/dL"))
    assert to_facts(r) == [("dx", "mspike", 3400)]
    assert to_facts(Checked()) == []
