"""The bench flags a number that got worse beyond its tolerance, and a suite that used to pass but now fails."""

import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("regress", Path(__file__).resolve().parents[1] / "bench" / "regress.py")
R = importlib.util.module_from_spec(spec)
spec.loader.exec_module(R)


def card(**suites):
    return {"suites": {k: {"status": v[0], "metrics": v[1], "notes": ["x"]} for k, v in suites.items()}}


def test_worse_beyond_tolerance_is_a_regression():
    prev = card(badge=("passed", {"planted_refused": 1.0}), coord=("passed", {"leases_calls": 40.0}))
    cur = card(badge=("passed", {"planted_refused": 0.98}), coord=("passed", {"leases_calls": 41.5}))
    rows, regs = R.compare(cur, prev)
    assert any("badge.planted_refused" in r for r in regs)
    assert not any("leases_calls" in r for r in regs)  # within tolerance 2.0


def test_better_or_informational_is_not_a_regression():
    prev = card(coord=("passed", {"leases_duplicate": 1.0, "none_duplicate": 5.0}))
    cur = card(coord=("passed", {"leases_duplicate": 0.0, "none_duplicate": 12.0}))
    assert R.compare(cur, prev)[1] == []


def test_failed_after_passing_and_skips():
    prev = card(intent=("passed", {"intent_acc": 1.0}), ui=("passed", {"failures": 0}))
    cur = card(intent=("failed", None), ui=("skipped", None))
    regs = R.compare(cur, prev)[1]
    assert any(r.startswith("intent:") for r in regs) and not any(r.startswith("ui") for r in regs)


def test_first_run_has_nothing_to_compare():
    rows, regs = R.compare(card(badge=("passed", {"items": 240})), None)
    assert regs == [] and rows[0]["before"] is None


def test_script_crash_without_a_fail_line_is_not_a_pass(tmp_path, monkeypatch):
    (tmp_path / "tools").mkdir()
    (tmp_path / "tools" / "probe.py").write_text("raise RuntimeError('stopped')")
    monkeypatch.setattr(R, "REPO", tmp_path)
    monkeypatch.setattr(R, "sh", lambda *a, **kw: (1, "", "RuntimeError: stopped", 0.1))
    with pytest.raises(RuntimeError, match="exited 1"):
        R._script_suite("probe.py", lambda p: [R.PY, str(p)])
