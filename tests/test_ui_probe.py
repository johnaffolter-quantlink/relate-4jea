"""Real-browser probe of the built page. Slow (about 100 s) and needs Chrome: run with PROBE=1 pytest tests/test_ui_probe.py."""

import os
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
P8 = ROOT / "spec"
sys.path.insert(0, str(ROOT / "tools"))

pytestmark = pytest.mark.skipif(
    not (os.environ.get("PROBE") and shutil.which("google-chrome")), reason="set PROBE=1 and install Chrome"
)


def test_page_probe_has_no_failures():
    pytest.importorskip("playwright")
    import ui_probe

    rows = ui_probe.run()
    assert [r for r in rows if not r[3]] == []
