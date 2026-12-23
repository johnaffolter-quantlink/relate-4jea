"""The same input has to produce the same bytes.

These artefacts are committed so a reviewer can read them and so a result can be traced back to the run that
produced it. That only works if the pipeline is reproducible, and three of its six stages were not: the
near-duplicate pairs, a community's institutions and a theme's tags all came out in a different order on
every run.

None of it was random. Each came from iterating a set, and Python salts string hashing per process, so set
order changes between runs and not within one. A test that runs the same stage twice in one process would
have passed while the bug was live. These run it under two different hash seeds, which is what makes the
difference show.
"""

import hashlib
import importlib.util
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
REPOS = Path("/home/claude/peptide_repos")


def under_seed(args, seed, cwd=None):
    env = {"PYTHONPATH": str(ROOT), "PATH": "/usr/bin:/bin", "PYTHONHASHSEED": str(seed)}
    return subprocess.run([sys.executable, *args], cwd=cwd or ROOT, capture_output=True, text=True, env=env)


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def test_the_generated_rules_are_the_same_under_any_hash_seed():
    out = ROOT / "localguide/ontology/rules_myeloma.yaml"
    seen = set()
    for seed in (0, 1, 2):
        r = under_seed(["localguide/ontology/gen_myeloma.py"], seed)
        assert r.returncode == 0, r.stderr
        seen.add(digest(out))
    assert len(seen) == 1, "the generated ontology differs between runs"


@pytest.mark.skipif(not REPOS.exists(), reason="ACP repositories not cloned")
@pytest.mark.skipif(importlib.util.find_spec("numpy") is None, reason="the research extra is not installed")
def test_the_peptide_analysis_is_the_same_under_any_hash_seed(tmp_path):
    """This is the stage that was wrong: the k-mers of a sequence are collected in a set, and the order they
    were inserted into the index reached the list of near-duplicate pairs."""
    seen = set()
    for seed in (0, 1, 2):
        out = tmp_path / f"p{seed}.json"
        r = under_seed(["-m", "localguide.research.peptides", str(REPOS), str(out)], seed)
        assert r.returncode == 0, r.stderr
        seen.add(digest(out))
    assert len(seen) == 1, "the peptide analysis differs between runs"


def test_candidate_pairs_come_back_in_a_fixed_order():
    pep = pytest.importorskip("localguide.research.peptides", reason="the research extra is not installed")
    seqs = [
        "GLWSKIKEVGKEAAKAAAKAAGKAALGAVSEAV",
        "GLWSKIKEVGKEAAKAAAKAAGKAALGAVSEAA",
        "KWKLFKKIEKVGQNIRDGIIKAGPAVAVVGQAT",
        "KWKLFKKIEKVGQNIRDGIIKAGPAVAVVGQAA",
    ]
    got = pep.kmer_pairs(seqs)
    assert got == sorted(got)


def test_ties_are_broken_by_the_key_not_by_insertion_order():
    from localguide.stable import top

    a = Counter()
    for k in ("zebra", "ant", "moose"):
        a[k] = 3
    b = Counter()
    for k in ("moose", "zebra", "ant"):  # the same counts, inserted the other way round
        b[k] = 3
    assert top(a) == top(b) == [("ant", 3), ("moose", 3), ("zebra", 3)]
    assert a.most_common() != b.most_common(), "if this ever holds, the helper is no longer needed"
    assert top(Counter({"a": 1, "b": 9}), 1) == [("b", 9)]


def test_the_hash_seed_really_does_change_set_order():
    """If this ever fails, the tests above have stopped testing anything: they would be comparing two runs
    that were identical for a reason other than the code being correct."""
    code = "print(list({'alpha','beta','gamma','delta','epsilon','zeta'}))"
    orders = {under_seed(["-c", code], s).stdout for s in range(6)}
    assert len(orders) > 1
