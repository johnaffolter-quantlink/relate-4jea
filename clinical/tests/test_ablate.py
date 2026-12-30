"""The ablation harness: the parts that exist to stop a result being believed when it should not be."""

from pathlib import Path

import pytest

np = pytest.importorskip("numpy", reason="the research extra is not installed")
ab = pytest.importorskip("localguide.research.ablate", reason="the research extra is not installed")

ARMS = Path(__file__).parents[1] / "localguide/research/arms/peptide_graph.yaml"


def design(**kw):
    d = dict(
        question="q",
        unit="u",
        metric="m",
        baseline="a",
        primary="b",
        mde=0.01,
        seeds=[1, 2],
        arms=[ab.Arm("a", {"v": 0}), ab.Arm("b", {"v": 1})],
    )
    d.update(kw)
    return ab.Design(**d)


def make(effect, n=400, noise=0.0, seed=0):
    """A run function where arm b beats arm a by exactly `effect` per unit."""
    r = np.random.default_rng(seed)
    base = r.random(n)

    def fn(knobs, s):
        extra = r.normal(0, noise, n) if noise else 0
        return {"score": base + knobs["v"] * effect + extra, "ids": list(range(n))}

    return fn


def test_the_seal_covers_the_plan_and_nothing_else():
    a, b = design(), design()
    assert a.seal() == b.seal()
    assert design(mde=0.02).seal() != a.seal()
    assert design(arms=[ab.Arm("a", {"v": 0}), ab.Arm("b", {"v": 2})]).seal() != a.seal()
    assert design(primary="a").seal() != a.seal()
    # a note is commentary, not part of the plan, so it must not change the seal
    assert design(arms=[ab.Arm("a", {"v": 0}, "x"), ab.Arm("b", {"v": 1}, "y")]).seal() == a.seal()


def test_a_broken_plan_is_refused_before_anything_runs():
    with pytest.raises(ValueError, match="share a name"):
        design(arms=[ab.Arm("a", {}), ab.Arm("a", {})]).check()
    with pytest.raises(ValueError, match="not one of the arms"):
        design(primary="nope").check()


def test_an_arm_that_changes_the_split_is_refused():
    d = design()

    def fn(knobs, s):
        n = 10 if knobs["v"] else 12
        return {"score": np.zeros(n), "ids": list(range(n))}

    with pytest.raises(ValueError, match="different set"):
        ab.run(d, fn)


def test_a_real_effect_is_found():
    d = design(mde=0.01)
    rep = ab.report(d, ab.run(d, make(0.05)), boot=400)
    r = rep["arms"][0]
    assert r["effect"] == pytest.approx(0.05, abs=1e-9)
    assert r["lo"] > 0 and r["verdict"] == "supported"


def test_no_effect_is_not_found():
    d = design()
    rep = ab.report(d, ab.run(d, make(0.0)), boot=400)
    assert rep["arms"][0]["verdict"].startswith("no effect measured")


def test_an_effect_below_the_declared_floor_is_refused_even_when_the_interval_excludes_zero():
    """This is the check the harness exists for: a difference can be real and still be worth nothing."""
    d = design(mde=0.02)
    rep = ab.report(d, ab.run(d, make(0.001)), boot=400)
    r = rep["arms"][0]
    assert r["lo"] > 0, "the effect is real"
    assert r["verdict"].startswith("too small to matter")


def test_several_arms_are_corrected_for_and_the_exploratory_ones_are_labelled():
    arms = [ab.Arm("a", {"v": 0})] + [ab.Arm(f"x{i}", {"v": 1}) for i in range(8)]
    d = design(arms=arms, primary="x0", mde=0.001)
    rep = ab.report(d, ab.run(d, make(0.01)), boot=400)
    for r in rep["arms"]:
        assert r["p_holm"] >= r["p"]
        assert ("exploratory" in r["verdict"]) == (not r["primary"])
    assert max(r["p_holm"] for r in rep["arms"]) >= min(r["p"] for r in rep["arms"]) * 1.5


def test_strata_split_the_same_effect_without_changing_the_whole():
    n = 400
    d = design(mde=0.001)
    half = list(range(0, n // 2)), list(range(n // 2, n))
    rep = ab.report(d, ab.run(d, make(0.05, n=n)), strata={"lo": half[0], "hi": half[1]}, boot=400)
    s = rep["arms"][0]["by_stratum"]
    assert s["lo"]["n"] == s["hi"]["n"] == n // 2
    assert s["lo"]["effect"] == pytest.approx(rep["arms"][0]["effect"], abs=1e-9)


def test_the_metric_is_given_the_positions_so_labels_can_be_looked_up():
    y = np.array([0, 0, 1, 1.0])
    d = design(seeds=[1], arms=[ab.Arm("a", {"v": 0}), ab.Arm("b", {"v": 1})])
    got = ab.run(d, lambda k, s: {"score": np.array([0.1, 0.2, 0.3, 0.4]) + k["v"], "ids": [0, 1, 2, 3]})
    seen = []

    def metric(scores, pos):
        seen.append(tuple(pos))
        assert len(scores) == len(pos)
        return float(y[pos].mean())

    ab.report(d, got, metric_fn=metric, boot=5)
    assert all(max(p) < 4 for p in seen)


def test_the_smallest_detectable_effect_shrinks_with_the_square_root_of_the_units():
    assert ab.detectable(100, 1.0) == pytest.approx(ab.detectable(400, 1.0) * 2, rel=1e-9)
    assert ab.detectable(335, 0.43) == pytest.approx(0.0656, abs=5e-4)  # the worked example in the arms file
    assert ab._z(0.975) == pytest.approx(1.959963985, abs=1e-6)
    assert ab._z(0.5) == pytest.approx(0.0, abs=1e-12)
    assert ab._z(0.001) == pytest.approx(-3.090232306, abs=1e-5)


def test_the_arms_file_loads_and_every_arm_is_declared():
    d = ab.from_yaml(ARMS)
    d.check()
    assert len(d.arms) == 16 and d.baseline == "logistic" and d.primary == "sage_all"
    assert all(a.knobs and a.note for a in d.arms)
