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
