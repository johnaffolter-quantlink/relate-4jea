import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_agent_loop_reranks_acts_and_leaves_the_store_alone():
    before = (ROOT / "store" / "sovctx.rl").stat().st_mtime
    r = subprocess.run(
        [sys.executable, "demo/agent_loop.py", "--rounds", "2"], cwd=ROOT, capture_output=True, text=True, timeout=180
    )
    assert r.returncode == 0, r.stderr
    assert len(re.findall(r"act: review ", r.stdout)) == 2
    first = [float(s) for s in re.findall(r"^\s+(\d+\.\d+)\s+blast", r.stdout.split("act:")[0], re.M)]
    assert first == sorted(first, reverse=True) and len(first) >= 2
    assert (ROOT / "store" / "sovctx.rl").stat().st_mtime == before
