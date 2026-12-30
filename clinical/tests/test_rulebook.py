"""The theorems about the rule base, and the proof that each check on them can fail."""

from pathlib import Path

import pytest
import yaml
from localguide import rulebook
from localguide.reasoning import Guard, Rule, RuleBase, _lean_bin, lean_check

ONTOLOGY = Path(__file__).parents[1] / "localguide" / "ontology"
needs_lean = pytest.mark.skipif(_lean_bin() is None, reason="lean not installed")


def real() -> RuleBase:
    return RuleBase.from_files(
        *[yaml.safe_load((ONTOLOGY / f).read_text()) for f in ("rules.yaml", "rules_myeloma.yaml")]
    )


def toy(low: str = "?V < 10", high: str = "?V >= 10") -> RuleBase:
    body = (("m", "?V"),)
    rules = [
        Rule("lo", 1, ("cat", "lo"), body, (Guard.parse(low),)),
        Rule("hi", 1, ("cat", "hi"), body, (Guard.parse(high),)),
    ]
    return RuleBase(rules, ["cat"])


def check(tmp_path, text: str) -> dict:
    f = tmp_path / "t.lean"
    f.write_text(text)
    return lean_check(f)


def test_no_rule_in_a_partition_is_dead():
    assert rulebook.dead_rules(real()) == []


def test_a_rule_that_cannot_fire_is_named():
    rb = toy()
    rb.rules.append(
        Rule(
            "never",
            1,
            ("cat", "x"),
            (("m", "?V"),),
            (Guard.parse("?V > 5"), Guard.parse("?V < 4")),
        )
    )
    assert rulebook.dead_rules(rb) == ["never"]


@needs_lean
def test_the_whole_rule_base_is_proved_on_standard_axioms(tmp_path):
    r = check(tmp_path, rulebook.export(real()))
    assert r["ok"], (r["untrusted"], r["output"])
    assert r["audited"] == r["theorems"] > 1000


@needs_lean
def test_lean_agrees_with_the_engine_at_boundaries(tmp_path):
    text, cases = rulebook.differential(real(), per_group=60)
    f = tmp_path / "d.lean"
    f.write_text(text)
    r = lean_check(f)
    assert r["ok"] and len(cases) > 500, r["output"]


@needs_lean
@pytest.mark.parametrize(
    "low,high",
    [("?V < 10", "?V > 10"), ("?V <= 10", "?V >= 10")],
    ids=["gap", "overlap"],
)
def test_a_gap_or_an_overlap_does_not_compile(tmp_path, low, high):
    assert check(tmp_path, rulebook.export(toy()))["ok"]
    assert not check(tmp_path, rulebook.export(toy(low, high)))["ok"]


@needs_lean
def test_a_guard_the_engine_reads_differently_is_caught(tmp_path):
    text, _ = rulebook.differential(toy())
    assert check(tmp_path, text)["ok"]
    wrong = text.replace(
        "def G_lo (x_V : Int) : Prop := x_V < (10000 : Int)",
        "def G_lo (x_V : Int) : Prop := x_V ≤ (10000 : Int)",
    )
    assert wrong != text and not check(tmp_path, wrong)["ok"]


@needs_lean
@pytest.mark.parametrize(
    "proof",
    [
        "theorem t : 1 = 2 := by sorry",
        "axiom cheat : False\ntheorem t : 1 = 2 := cheat.elim",
        "theorem t : (List.range 5).length = 5 := by native_decide",
    ],
    ids=["sorry", "axiom", "native_decide"],
)
def test_compiling_is_not_enough(tmp_path, proof):
    r = check(tmp_path, proof + "\n")
    assert r["checked"] and not r["ok"] and r["untrusted"]
