"""Every guide cell returns exactly its recorded table on the committed store."""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_guide_cells_match_recorded_output():
    r = subprocess.run([sys.executable, "tools/guides.py", "check"], cwd=ROOT, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
