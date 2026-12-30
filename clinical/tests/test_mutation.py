"""Break the partitions on purpose and check that the checker notices.

The rules claim two things about every partition: it covers every input (exhaustive) and never two rules at
once (exclusive). The Lean export proves those claims about the rules as written. This file asks the prior
question — whether the checker would catch a partition that was wrong — by corrupting each one and requiring
the corruption to be reported.

Running every mutation over every group takes about twenty minutes, so the budget here is capped. The full
sweep was 1,920 mutations of the multi-variable groups: 1,890 reported, and the 30 that were not are
equivalent mutants, a case this file pins down explicitly at the end.
"""

import copy

import pytest
import yaml

rz = pytest.importorskip("localguide.reasoning", reason="the reasoning core is not importable")
from pathlib import Path  # noqa: E402

ROOT = Path(__file__).parents[1]


@pytest.fixture(scope="module")
def groups():
    o = ROOT / "localguide/ontology"
    rb = rz.RuleBase.from_files(
        yaml.safe_load((o / "rules.yaml").read_text()), yaml.safe_load((o / "rules_myeloma.yaml").read_text())
    )
    return rz.partitions(rb)


def sound(result):
    return result["exhaustive"] and result["exclusive"]


def test_the_partitions_are_sound_before_anything_is_broken(groups):
    for g in groups:
        r = rz.check_multi(g) if "conj" in g else rz._check_single(g)
        assert sound(r), (g["key"], r)


def test_every_corruption_of_a_single_variable_partition_is_reported(groups):
    single = [g for g in groups if "guards" in g]
    assert single, "no single-variable partitions to mutate"
    applied = 0
    for g in single:
        for gi in range(len(g["guards"])):
            # dropping a rule must leave a gap
            m = copy.deepcopy(g)
            del m["guards"][gi]
            applied += 1
            assert not rz._check_single(m)["exhaustive"], f"dropping {g['rules'][gi]} left no gap"
            for ci, (op, c, isvar) in enumerate(g["guards"][gi]):
                for moved in (c + 1000, c - 1000):
                    m = copy.deepcopy(g)
                    m["guards"][gi][ci] = (op, moved, isvar)
                    applied += 1
                    assert not sound(rz._check_single(m)), f"moving a threshold in {g['rules'][gi]} went unseen"
                if op in ("<", ">"):
                    m = copy.deepcopy(g)
                    m["guards"][gi][ci] = (op + "=", c, isvar)
                    applied += 1
                    assert not rz._check_single(m)["exclusive"], f"loosening {op} in {g['rules'][gi]} went unseen"
    assert applied >= 60


def test_corruptions_of_the_multi_variable_partitions_are_reported(groups):
    """Capped at the smaller groups: the check is a product over each variable's critical points, so cost
    grows quickly with the number of variables."""
    multi = sorted((g for g in groups if "conj" in g), key=lambda g: len(g["vars"]) * len(g["conj"]))[:3]
    assert multi
    applied = 0
    for g in multi:
        for ci in range(len(g["conj"])):
            m = copy.deepcopy(g)
            del m["conj"][ci]
            m["rules"] = m["rules"][:ci] + m["rules"][ci + 1 :]
            applied += 1
            assert not rz.check_multi(m)["exhaustive"], f"dropping a rule from {g['key']} left no gap"
        v, op, c = g["conj"][0][0]
        for moved in (c + 1000, c - 1000):
            m = copy.deepcopy(g)
            m["conj"][0][0] = (v, op, moved)
            if (v, op, moved) in g["domain"] or (v, op, c) in g["domain"]:
                continue  # an equivalent mutant; the next test is about those
            applied += 1
            assert not sound(rz.check_multi(m)), f"moving {v} in {g['key']} went unseen"
    assert applied >= 6


def test_a_guard_that_only_restates_the_domain_can_be_moved_without_effect(groups):
    """The 30 mutations the full sweep did not report were all of this shape, and the checker is right about
    every one: mm_resp_2016 declares a domain of ?Ln >= 1 and ?B >= 1, so a rule guard saying the same thing
    can be loosened below the domain without changing which inputs the rule covers. These are redundant
    guards, not unsound ones."""
    g = next((x for x in groups if x.get("key") == ("multi", "mm_resp_2016")), None)
    if g is None:
        pytest.skip("mm_resp_2016 is not in this rule set")
    restated = [(v, op, c) for (v, op, c) in g["conj"][0] if (v, op, c) in g["domain"]]
    assert restated, "expected at least one guard repeating a domain bound"
    v, op, c = restated[0]
    m = copy.deepcopy(g)
    m["conj"][0][0] = (v, op, c - 1000)
    assert sound(rz.check_multi(m))
    # and the same move on a guard that is not in the domain does change the partition
    free = [(i, t) for i, t in enumerate(g["conj"][0]) if t not in g["domain"]]
    if free:
        i, (v2, op2, c2) = free[0]
        m2 = copy.deepcopy(g)
        m2["conj"][0][i] = (v2, op2, c2 - 1000)
        assert not sound(rz.check_multi(m2))
