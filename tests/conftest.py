import sys
from pathlib import Path

for p in (Path(__file__).resolve().parents[1] / "src",):
    sys.path.insert(0, str(p))


import pytest


@pytest.fixture(autouse=True)
def _meter_to_tmp(tmp_path, monkeypatch):
    """Agent calls made by tests are counted in a scratch file, never in the repo's improve/agent-calls.jsonl."""
    monkeypatch.setenv("SOVCTX_METER_PATH", str(tmp_path / "agent-calls.jsonl"))
