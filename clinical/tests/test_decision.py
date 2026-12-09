import pytest
from localguide.decision import InvalidSpec, analyze

SPEC = {
    "question": "Which option?",
    "scenarios": [{"name": "s1", "p": 0.6, "source": "my estimate"}, {"name": "s2", "p": 0.4, "source": "my estimate"}],
    "options": [
        {"name": "A", "payoffs": {"s1": 100, "s2": 0}},
        {"name": "B", "payoffs": {"s1": 40, "s2": 60}},
        {"name": "C", "payoffs": {"s1": 30, "s2": 50}},
    ],
}


def test_expected_value_evpi_regret_dominance():
    r = analyze(SPEC)
    assert r["expected_values"] == {"A": 60, "B": 48, "C": 38}
    assert r["best"] == "A"
    assert r["evpi"] == pytest.approx(24)  # 0.6*100 + 0.4*60 - 60
    assert r["max_regret"] == {"A": 60, "B": 60, "C": 70}
    assert r["dominated"] == ["C"]
    assert r["probability_sources"]["s1"] == "my estimate"


def test_sensitivity_threshold():
    r = analyze(SPEC)
    assert r["sensitivity"]["s1"] == [{"p": 0.5, "from": "B", "to": "A"}]
    assert not r["robust"]


def test_costs_lower_is_better():
    spec = {**SPEC, "higher_is_better": False}
    r = analyze(spec)
    assert r["best"] == "C" and r["expected_values"]["C"] == 38


@pytest.mark.parametrize(
    "mutate,msg",
    [
        (lambda s: s["scenarios"][0].pop("source"), "source"),
        (lambda s: s["scenarios"][0].update(p=0.9), "sum to 1"),
        (lambda s: s["options"][0]["payoffs"].pop("s2"), "lacks payoffs"),
        (lambda s: s.update(options=s["options"][:1]), "two options"),
    ],
)
def test_invalid_specs(mutate, msg):
    import copy

    s = copy.deepcopy(SPEC)
    mutate(s)
    with pytest.raises(InvalidSpec, match=msg):
        analyze(s)
