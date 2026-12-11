"""A collection error must never become a publishable test count."""

from types import SimpleNamespace

import pytest

from tools import facts


@pytest.mark.parametrize("status,stdout", [(1, "400 tests collected\nERROR collecting a test"), (0, "no test count")])
def test_collection_failure_stops_facts(monkeypatch, status, stdout):
    monkeypatch.setattr(
        facts.subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=status, stdout=stdout, stderr="")
    )
    with pytest.raises(RuntimeError, match="collection"):
        facts.facts()


def test_count_comes_from_summary_not_a_test_name(monkeypatch):
    monkeypatch.setattr(
        facts.subprocess,
        "run",
        lambda *a, **k: SimpleNamespace(
            returncode=0,
            stdout="test_example.py::test_error[400 tests collected]\n416 tests collected in 0.2s\n",
            stderr="",
        ),
    )
    assert facts.facts()["tests"] == "416"


def test_prose_counts_match_the_repo():
    """README and Devpost text quote the pack and tool counts; they must be the repo's own."""
    import re
    from pathlib import Path

    from sovctx import mcp_server as m

    root = Path(__file__).resolve().parent.parent
    packs = sum(1 for p in (root / "packs").iterdir() if (p / "pack.json").exists())
    readme, devpost = ((root / n).read_text() for n in ("README.md", "DEVPOST.md"))
    assert re.search(rf"loads {packs} data packs", readme), "README pack count drifted"
    assert re.search(rf"\*\*Optional data packs:\*\* {packs} packs", devpost), "DEVPOST pack count drifted"
    assert f"`SOVCTX_TOOLS=all` lists {len(m.TOOLS)}" in readme, "README tool count drifted"
