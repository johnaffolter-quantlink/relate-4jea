"""Real agent processes on one store, no model (--offline-ms): leases waste no model call, kills lose nothing,
and every landed note is on disk exactly once after reopen."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
STORE = ROOT / "store" / "sovctx.rl"


@pytest.mark.skipif(not STORE.exists(), reason="needs the built store")
def test_leases_waste_no_call_and_kills_lose_nothing(tmp_path):
    out = tmp_path / "run.json"
    subprocess.run(
        [
            sys.executable,
            str(ROOT / "bench" / "agents_live.py"),
            "--mode",
            "both",
            "--kill-every",
            "3",
            "--offline-ms",
            "40",
            "--out",
            str(out),
        ],
        check=True,
        timeout=300,
        capture_output=True,
        env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
    )
    res = json.loads(out.read_text())
    for m in ("blind", "leases"):
        assert res[m]["notes_after_reopen"] == res[m]["expected_notes"]
        assert res[m]["duplicate_notes"] == 0
    assert res["leases"]["wasted_calls"] == 0
    assert res["leases"]["model_calls"] == res["leases"]["expected_notes"]
    assert res["blind"]["wasted_calls"] > 0  # the collision the leases remove
    assert res["leases"]["killed"] >= 1


@pytest.mark.parametrize("layout", ["rl", "dir", "dir-json"])
def test_a_killed_writer_keeps_every_acknowledged_write_under_full(layout):
    r = subprocess.run(
        [
            sys.executable,
            str(ROOT / "bench" / "agents_live.py"),
            "--crash-desk",
            "--layout",
            layout,
            "--durability",
            "full",
            "--commits",
            "300",
        ],
        check=True,
        timeout=120,
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
    )
    res = json.loads(r.stdout)
    assert res["all_acknowledged_kept"] and res["contiguous"] and res["lost_acknowledged"] == 0


def test_lanes_render(tmp_path):
    sys.path.insert(0, str(ROOT / "bench"))
    import agents_lanes

    page = agents_lanes.render(json.loads((ROOT / "bench" / "runs" / "agents-live-nemotron.json").read_text()))
    assert "wasted model call" in page and page.count("<svg") == 2
