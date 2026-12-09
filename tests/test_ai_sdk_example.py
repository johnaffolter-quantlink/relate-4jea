"""The AI SDK example's no-model check passes when its packages are installed (npm install in examples/ai-sdk)."""

import shutil
import subprocess
from pathlib import Path

import pytest

DIR = Path(__file__).resolve().parents[1] / "examples" / "ai-sdk"


@pytest.mark.skipif(
    not (DIR / "node_modules" / "@relate" / "relate").exists() or not shutil.which("node"),
    reason="npm install in examples/ai-sdk first",
)
def test_ai_sdk_tools_read_and_refuse_writes():
    r = subprocess.run(["node", "sovctx-tools.mjs"], cwd=DIR, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
    assert '"refused' in r.stdout and "refused by the engine" in r.stdout
