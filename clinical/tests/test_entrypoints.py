"""Every entry point has to answer being run wrongly.

These scripts sit at the end of long pipelines and are usually run from a command someone wrote down weeks
earlier. Each one used to answer a missing argument with an IndexError traceback, which says nothing about
what it wanted. Each should now print the command line it expects and exit 2, and `--help` should succeed.
"""

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
# Several of these import a third-party package at module level, and the research extra is optional: CI
# installs none of it. They are skipped there rather than dropped, since the point of this file is that each
# entry point explains itself, and that is worth checking wherever it can run.
NEEDS = {
    "localguide.research.peptides": "numpy",
    "localguide.research.graphlearn": "numpy",
    "localguide.research.commpass": "numpy",
    "localguide.research.analyze": "numpy",
    "localguide.research.review": "numpy",
    "localguide.research.graph": None,
    "localguide.research.llm_guard": None,
    "examples/nhanes.py": "pandas",
}


def targets():
    out = []
    for name, needs in NEEDS.items():
        argv = [name] if name.endswith(".py") else ["-m", name]
        marks = (
            []
            if needs is None or importlib.util.find_spec(needs)
            else [pytest.mark.skip(reason=f"{needs} is not installed")]
        )
        out.append(pytest.param(argv, marks=marks, id=name))
    return out


def run(args):
    return subprocess.run(
        [sys.executable, *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        env={"PYTHONPATH": str(ROOT), "PATH": "/usr/bin:/bin"},
    )


@pytest.mark.parametrize("target", targets())
def test_run_with_no_arguments_prints_how_to_run_it(target):
    r = run(target)
    assert r.returncode == 2, r.stderr
    assert "Traceback" not in r.stderr
    first = r.stderr.strip().splitlines()[0]
    assert first.startswith("python"), first  # the command line, not a description of one
    assert "<" in first and ">" in first  # with its arguments named
    assert "got 0" in r.stderr


@pytest.mark.parametrize("target", targets())
def test_asking_for_help_succeeds(target):
    r = run([*target, "--help"])
    assert r.returncode == 0 and r.stdout.strip().startswith("python")


def test_the_generator_runs_the_way_its_own_docstring_says():
    """Its docstring used to say `python -m localguide.ontology.gen_myeloma`, which has never worked: the
    ontology directory shares its name with localguide/ontology.py, so it cannot also be a package without
    shadowing that module. Making it one fixed the generator and broke every import of Upper. The
    instruction was wrong, not the layout."""
    assert not (ROOT / "localguide/ontology/__init__.py").exists()
    from localguide.ontology import Upper  # noqa: F401  the module the directory would hide

    doc = (ROOT / "localguide/ontology/gen_myeloma.py").read_text()
    said = doc.split("Run `", 1)[1].split("`", 1)[0]
    assert said == "PYTHONPATH=. python3 localguide/ontology/gen_myeloma.py"
    r = run([said.split()[-1]])
    assert r.returncode == 0, r.stderr
    # and it is idempotent: the committed YAML is what it writes
    assert subprocess.run(
        ["git", "diff", "--quiet", "--", "localguide/ontology/rules_myeloma.yaml"], cwd=ROOT
    ).returncode in (0, 128)  # 128 when this copy is not a git checkout


def test_too_many_arguments_is_refused_too():
    r = run(["-m", "localguide.research.llm_guard", "a.json", "b.json"])
    assert r.returncode == 2 and "got 2" in r.stderr


def test_the_review_stage_accepts_the_ledger_that_actually_exists():
    """Its claims argument was read as JSON whatever the file was called, and the only claims ledger in the
    tree is YAML. So the real ledger could never be passed: the stage either stopped on a decoder error or
    went ahead with no claims at all, which is worse, because the ledger is what decides whether a figure is
    grounded."""
    rv = pytest.importorskip("localguide.research.review", reason="the research extra is not installed")
    ledger = ROOT / "localguide/packs/claims/myeloma.yaml"
    got = rv._claims(ledger)
    assert got and got["claims"], "the YAML ledger did not load"
    assert rv._claims(ROOT / "nothing-here.json") is None
    usage = run(["-m", "localguide.research.review"]).stderr
    assert "claims.yaml" in usage, "the usage still promises only JSON"


def test_the_review_stage_reads_a_json_ledger_too(tmp_path):
    rv = pytest.importorskip("localguide.research.review", reason="the research extra is not installed")
    p = tmp_path / "claims.json"
    p.write_text('{"claims": [{"evidence": "x", "values": [1]}]}')
    assert rv._claims(p)["claims"][0]["evidence"] == "x"
