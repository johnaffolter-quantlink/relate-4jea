import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_scratch_agent_discovers_loads_runs_and_leaves_the_store_alone():
    before = (ROOT / "store" / "sovctx.rl").stat().st_mtime
    r = subprocess.run(
        [sys.executable, "demo/agent_from_scratch.py"], cwd=ROOT, capture_output=True, text=True, timeout=120
    )
    assert r.returncode == 0, r.stderr
    assert "12 tools listed over MCP" in r.stdout
    assert "template chosen: rests-on" in r.stdout
    sizes = [int(n) for n in re.findall(r"sovctx_why.*->\s+(\d+) chars", r.stdout)]
    assert len(sizes) == 2 and sizes[1] > sizes[0], "the recorded verdict must show up in the second why"
    assert (ROOT / "store" / "sovctx.rl").stat().st_mtime == before
