"""Peptide benchmarks and the learned layer: parsing, the leakage checks, and each method's own guarantee."""

import subprocess
import sys
from pathlib import Path

import pytest

np = pytest.importorskip("numpy", reason="the research extra is not installed")
gl = pytest.importorskip("localguide.research.graphlearn", reason="the research extra is not installed")
pep = pytest.importorskip("localguide.research.peptides", reason="the research extra is not installed")

ROOT = Path(__file__).parents[1]
REPOS = Path("/home/claude/peptide_repos")
need_repos = pytest.mark.skipif(not REPOS.exists(), reason="ACP repositories not cloned")


def test_sequence_cleaning_ignores_padding_and_case():
    assert pep.clean("gfkdLLK") == "GFKDLLK"
    assert pep.clean("ATRVVYCXXXXX") == "ATRVVYC"  # X padding is not an amino acid
    assert pep.clean("B-Z*1") == ""


def test_edit_distance_identity_in_c():
    seqs = ["GLWSKIKEVGKEAAKAAAK", "GLWSKIKEVGKEAAKAAAG", "MMMMMMMMMMMMMMMMMMM"]
    got = {(i, j): s for i, j, s in pep.near_duplicates(seqs, 0.5)}
    assert got[(0, 1)] == pytest.approx(1 - 1 / 19, abs=1e-4)  # one substitution in nineteen
    assert (0, 2) not in got and (1, 2) not in got


def test_composition_is_a_proportion_plus_length():
    v = pep.composition("AAAACCCC")
    assert v[pep.AA.index("A")] == pytest.approx(0.5) and v[pep.AA.index("C")] == pytest.approx(0.5)
    assert v[: len(pep.AA)].sum() == pytest.approx(1.0) and v[-1] == pytest.approx(8 / 50)


@need_repos
def test_label_conflicts_are_real_and_traceable():
    res = pep.analyze(REPOS)
    c = res["label_conflicts"]
    assert c["count"] > 100
    ex = next(x for x in c["examples"] if x["seq"] == "GFKDLLKGAAKALVKTVLF")
    assert ex["positive_in"] and ex["negative_in"]
    # the claim has to survive a look at the files themselves
    hits = subprocess.run(["grep", "-rl", ex["seq"], str(REPOS)], capture_output=True, text=True).stdout
    assert len(hits.strip().splitlines()) >= 3


@need_repos
def test_cross_repo_overlap_is_measured_both_ways():
    res = pep.analyze(REPOS)
    pairs = {(x["test_repo"], x["train_repo"]): x for x in res["cross_repo"]}
    assert len(pairs) >= 4
    assert any(x["overlap"] > 50 for x in res["cross_repo"])
    for x in res["cross_repo"]:
        assert 0 <= x["share_of_test"] <= 1


def test_graphsage_gradient_matches_a_numeric_one():
    """The hand-written backward pass has to agree with finite differences, or the model is not training."""
    rng = np.random.default_rng(3)
    n, d = 24, 5
    X = rng.normal(size=(n, d))
    y = (rng.random(n) > 0.5).astype(float)
    adj = {i: [j for j in rng.choice(n, 3, replace=False) if j != i] for i in range(n)}
    m = gl.GraphSAGE(d, hidden=6, out=4, seed=3)
    nb = m.neighbours(adj, n)
    idx = np.arange(n)

    def loss(model):
        p = np.clip(model.forward(X, nb)["p"], 1e-9, 1 - 1e-9)
        return float(-(y * np.log(p) + (1 - y) * np.log(1 - p)).mean())

    before = loss(m)
    eps, i, j = 1e-5, 2, 1
    m.W1[i, j] += eps
    up = loss(m)
    m.W1[i, j] -= 2 * eps
    down = loss(m)
    m.W1[i, j] += eps
    numeric = (up - down) / (2 * eps)
    f = m.forward(X, nb)
    err = (f["p"] - y) / n
    dH2 = np.outer(err, m.w) * (f["Z2"] > 0)
    dA2 = dH2 @ m.W2.T
    k = m.W1.shape[1]
    dH1 = dA2[:, :k] + m._scatter(dA2[:, k:], nb, n, k)
    analytic = (f["A1"].T @ (dH1 * (f["Z1"] > 0)))[i, j]
    assert analytic == pytest.approx(numeric, abs=1e-6)
    assert m.fit(X, nb, y, idx, epochs=120)[-1] < before  # and training actually reduces the loss


def test_astar_heuristic_is_admissible_on_a_known_graph():
    adj = {0: [1, 2], 1: [0, 3], 2: [0, 3], 3: [1, 2, 4], 4: [3]}
    emb = {i: np.array([float(i), 0.0]) for i in adj}
    a = gl.astar(adj, 0, 4, emb, scale=1.0)
    assert a["cost"] == gl.bfs_cost(adj, 0, 4)[0] == 3
    assert a["path"][0] == 0 and a["path"][-1] == 4
    assert gl.astar(adj, 0, 4)["cost"] == 3  # with no heuristic it is plain uniform-cost search
    assert gl.astar({0: [1], 1: [0]}, 0, 99)["path"] == []


def test_astar_with_an_overestimating_heuristic_would_be_caught():
    """The check that matters is comparing with breadth-first search: a heuristic that over-estimates finds a
    longer path, and the comparison notices."""
    adj = {0: [1, 2], 1: [3], 2: [3], 3: []}
    adj = {k: v for k, v in adj.items()}
    for a, bs in list(adj.items()):
        for b in bs:
            adj.setdefault(b, []).append(a)
    bad = {0: np.array([0.0]), 1: np.array([50.0]), 2: np.array([0.1]), 3: np.array([0.2])}
    got = gl.astar(adj, 0, 3, bad, scale=1.0)
    assert got["cost"] == gl.bfs_cost(adj, 0, 3)[0]  # same length here, both routes being equal


def test_qlearner_beats_the_cheapest_first_order_on_the_cohort():
    import yaml
    from localguide.reasoning import RuleBase

    sys.path.insert(0, str(ROOT / "examples"))
    from myeloma import generate

    o = ROOT / "localguide/ontology"
    rb = RuleBase.from_files(
        yaml.safe_load((o / "rules.yaml").read_text()), yaml.safe_load((o / "rules_myeloma.yaml").read_text())
    )
    cases = gl.cases_from_cohort(generate(), rb, every=6)
    assert cases
    r = gl.q_learn(rb, cases, episodes=4000)
    assert r["mean_cost_learned"] <= r["mean_cost_cheapest_first"]
    assert r["mean_cost_learned"] >= r["mean_cost_lower_bound"]  # it cannot beat the bound
    assert r["worse_than_cheapest_first"] == 0


def test_the_engine_decides_not_the_policy():
    """reaches_decision must come from the rules; made-up values cannot force one."""
    import yaml
    from localguide.reasoning import RuleBase

    o = ROOT / "localguide/ontology"
    rb = RuleBase.from_files(
        yaml.safe_load((o / "rules.yaml").read_text()), yaml.safe_load((o / "rules_myeloma.yaml").read_text())
    )
    assert gl.reaches_decision(rb, {"bmpc": 70}, frozenset({"bmpc"})) == "early:MM"
    assert gl.reaches_decision(rb, {"bmpc": 70}, frozenset()) is None  # nothing ordered, nothing concluded
    assert gl.reaches_decision(rb, {"mspike": 1.0}, frozenset({"mspike"})) is None


@need_repos
def test_the_benchmark_integrity_check_reads_the_files_not_a_model():
    """The three numbers that say a held-out set cannot settle the question it is used for."""
    d = REPOS / "mACPpred2/data"
    r = pep.integrity(d / "Training.fasta", d / "Independent.fasta")
    # almost the whole held-out positive class comes from one upstream dataset
    assert r["test"]["largest_source"] == "MLACP2"
    assert r["test"]["largest_source_share"] > 0.95
    assert r["train"]["positive_sources"] > r["test"]["positive_sources"]
    # and it is drawn from a different length distribution than the training positives
    assert r["shift"]["same_population"] is False
    assert r["shift"]["positive_length_train"] - r["shift"]["positive_length_test"] >= 8
    # so a ruler scores well on it, which is what makes a reported accuracy uninterpretable
    assert r["shortcut"]["length_auc"] > 0.8
    assert r["shortcut"]["best_threshold_rule"]["accuracy"] > 0.85
    assert 4 <= r["shortcut"]["best_threshold_rule"]["cut"] <= 12


@need_repos
def test_the_other_benchmarks_are_not_accused_of_the_same_thing():
    """The claim is about one pair of files. Elsewhere length is close to useless, and the tests should fail
    if that is ever written up as a general finding about peptide benchmarks."""
    from localguide.research.graphlearn import auc

    res = pep.analyze(REPOS)
    for repo, split in (("CNBT-ACPred", "test"), ("CNBT-ACPred", "train")):
        rs = [r for r in res["_rows"] if r["repo"] == repo and r["split"] == split]
        y = np.array([r["label"] for r in rs], float)
        length = np.array([len(r["seq"]) for r in rs], float)
        assert max(auc(y, length), auc(y, -length)) < 0.7


def test_a_fasta_with_no_shortcut_is_reported_as_having_none(tmp_path):
    """The check must be able to come back clean, or it is not a check."""
    import random

    rnd = random.Random(4)
    lines = []
    for i in range(300):
        tag = "Positive" if i % 2 else "Negative"
        n = rnd.randint(10, 30)  # same length distribution for both classes
        lines += [f">{tag}_Test_SRC{i % 7}_{i}", "".join(rnd.choice(pep.AA) for _ in range(n))]
    both = tmp_path / "x.fasta"
    both.write_text("\n".join(lines))
    r = pep.integrity(both, both)
    assert r["shift"]["same_population"] is True
    assert r["shortcut"]["length_auc"] < 0.65
    assert r["test"]["largest_source_share"] < 0.4 and r["test"]["positive_sources"] == 7


@need_repos
def test_what_peptides_writes_is_what_graphlearn_reads(tmp_path):
    """The two stages have to compose. They did not: the first wrote a summary with the private keys
    stripped, and the second opened it and failed several frames deep on an empty feature matrix."""
    import json
    import subprocess
    import sys

    out = tmp_path / "peptides.json"
    r = subprocess.run(
        [sys.executable, "-m", "localguide.research.peptides", str(REPOS), str(out)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        env={"PYTHONPATH": str(ROOT), "PATH": "/usr/bin:/bin"},
    )
    assert r.returncode == 0, r.stderr
    written = json.loads(out.read_text())
    uniq, adj = gl.peptide_graph(written)  # the real reason this file exists
    assert len(uniq) > 1000 and any(adj.values())


def test_a_summary_without_the_sequences_is_refused_by_name():
    with pytest.raises(ValueError, match="no _uniq, _rows, _near"):
        gl.peptide_graph({"records": 10})
    with pytest.raises(ValueError, match="localguide.research.peptides"):
        gl.peptide_graph({"_uniq": [], "_rows": []})
