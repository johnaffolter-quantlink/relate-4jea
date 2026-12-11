import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).parents[1] / "examples"))
from cohort import generate  # noqa: E402
from localguide.forecast import run_trials, seal  # noqa: E402

PACK = yaml.safe_load((Path(__file__).parents[1] / "localguide/packs/health.yaml").read_text())
T = run_trials(generate(), PACK["causal"])


def test_point_in_time_no_leakage():
    assert T["rows"] and all(r["leak_ok"] for r in T["rows"])
    assert all(r["cutoff"] < r["target"] for r in T["rows"])


def test_seals_verify_and_tamper_fails():
    assert all(r["verified"] for r in T["rows"])
    r = T["rows"][0]
    assert seal({"point": r["point"] + 1, "lo": r["lo"], "hi": r["hi"]}, r["nonce"]) != r["commit"]


def test_blinding_hides_events_and_identity():
    assert not any(r["saw_events"] for r in T["rows"] if r["arm"] != "open")
    assert any(r["saw_events"] for r in T["rows"] if r["arm"] == "open")
    for arm in ("blind", "double_blind"):
        codes = set(T["code_book"]["agents"][arm].values())
        assert codes.isdisjoint({a["id"] for a in T["agents"]})


def test_blinded_mechanistic_equals_trend():
    by = {(r["pid"], r["m"], r["cutoff"], r["arm"], r["agent"]): r["point"] for r in T["rows"]}
    for (pid, m, c, arm, ag), p in by.items():
        if arm == "blind" and ag == "mechanistic":
            assert abs(p - by[(pid, m, c, arm, "trend")]) < 1e-9


def test_alignment_brings_every_agent_near_nominal_coverage():
    """Split-conformal on earlier cutoffs only: under-covering agents rise to about 80%, none overshoots far."""
    for b in T["board"]:
        assert b["verified"] == b["n"] and b["leak_ok"]
        assert 0.75 <= b["coverage_aligned"] <= 0.95, b
    assert any(b["coverage_raw_on_aligned"] < 0.75 for b in T["board"])


def test_seeing_events_helps_only_agents_that_use_them():
    s = {(b["arm"], b["agent"]): b["scaled_mae"] for b in T["board"]}
    assert s[("open", "mechanistic")] < s[("blind", "mechanistic")]
    assert s[("open", "trend")] == s[("blind", "trend")]


def test_published_table_reverifies_from_canonical_text():
    import hashlib
    import json

    t = run_trials(generate(), PACK["causal"], keep_rows=False)
    c = t["cols"]
    for x in t["table"]:
        r = dict(zip(c, x))
        canon = json.dumps(
            {k: f"{float(r[k]):.3f}" for k in ("point", "lo", "hi")}, sort_keys=True, separators=(",", ":")
        )
        assert hashlib.sha256((canon + r["nonce"]).encode()).hexdigest()[:16] == r["commit"]
