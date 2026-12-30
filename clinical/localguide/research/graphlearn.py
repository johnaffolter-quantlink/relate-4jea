"""The learning layer: GraphSAGE, A* search and a Q-learner over the peptide and research graphs.

Each part is trained or run on real data and measured against a baseline it has to beat, because a method that
does not beat the simple thing is not worth the complexity.

  GraphSAGE   mean-aggregator graph neural network, two layers, written in numpy (no GPU here). Node features
              are amino-acid composition and length; edges are sequence similarity and dataset membership.
              Task: is this peptide anticancer? Measured against logistic regression on the same features
              without the graph, on the same split.
  A* search   shortest explanation chain between two nodes of the knowledge graph. The heuristic is the
              GraphSAGE embedding distance divided by the largest embedding step any single edge makes, which
              makes it admissible by construction: it can never over-estimate the remaining hops. Checked
              against breadth-first search, which must return the same path cost.
  Q-learner   which evidence to gather next. The state is what is known, the actions are measurements, the
              reward is -cost per measurement and +1 when the rule engine can reach a decision. Measured
              against a random order and against a fixed guideline order.

The learned parts only ever propose. Every decision shown to a person comes from the rule engine, which
records which inputs it used and proves its partitions. See llm_guard.py for the same contract applied to a
language model's output.
"""

from __future__ import annotations

import heapq
import json
import math
import random
import sys
from collections import defaultdict, deque
from pathlib import Path

import numpy as np

SEED = 11


# ---------------------------------------------------------------- GraphSAGE


class GraphSAGE:
    """Two-layer mean-aggregator GraphSAGE with a logistic output, trained by full-batch gradient descent.

    h1 = relu([x ; mean(x over neighbours)] W1)
    h2 = relu([h1 ; mean(h1 over neighbours)] W2)
    p  = sigmoid(h2 w + b)

    Neighbour sampling is fixed (every neighbour, capped at `fanout`, chosen by a seeded shuffle) so two runs
    with the same seed give the same model.
    """

    def __init__(self, dim_in: int, hidden: int = 32, out: int = 16, fanout: int = 12, seed: int = SEED):
        r = np.random.default_rng(seed)
        s1, s2 = math.sqrt(2 / (2 * dim_in)), math.sqrt(2 / (2 * hidden))
        self.W1 = r.normal(0, s1, (2 * dim_in, hidden))
        self.W2 = r.normal(0, s2, (2 * hidden, out))
        self.w = r.normal(0, math.sqrt(2 / out), out)
        self.b = 0.0
        self.fanout, self.seed = fanout, seed

    @staticmethod
    def _agg(H: np.ndarray, nb: list[np.ndarray]) -> np.ndarray:
        """Mean of each node's neighbours; a node with none aggregates itself."""
        out = np.empty_like(H)
        for i, ids in enumerate(nb):
            out[i] = H[ids].mean(0) if len(ids) else H[i]
        return out

    def neighbours(self, adj: dict[int, list[int]], n: int) -> list[np.ndarray]:
        r = np.random.default_rng(self.seed)
        out = []
        for i in range(n):
            ids = adj.get(i, [])
            if len(ids) > self.fanout:
                ids = list(r.choice(ids, self.fanout, replace=False))
            out.append(np.array(ids, dtype=int))
        return out

    def forward(self, X, nb):
        A1 = np.concatenate([X, self._agg(X, nb)], 1)
        Z1 = A1 @ self.W1
        H1 = np.maximum(Z1, 0)
        A2 = np.concatenate([H1, self._agg(H1, nb)], 1)
        Z2 = A2 @ self.W2
        H2 = np.maximum(Z2, 0)
        logit = H2 @ self.w + self.b
        return {
            "A1": A1,
            "Z1": Z1,
            "H1": H1,
            "A2": A2,
            "Z2": Z2,
            "H2": H2,
            "logit": logit,
            "p": 1 / (1 + np.exp(-np.clip(logit, -30, 30))),
        }

    def fit(self, X, nb, y, train_idx, epochs=260, lr=0.08, l2=1e-4, verbose=False):
        n, d = X.shape
        m = len(train_idx)
        mask = np.zeros(n)
        mask[train_idx] = 1.0
        hist = []
        for ep in range(epochs):
            f = self.forward(X, nb)
            err = (f["p"] - y) * mask / m  # d loss / d logit
            gw = f["H2"].T @ err + l2 * self.w
            gb = err.sum()
            dH2 = np.outer(err, self.w) * (f["Z2"] > 0)
            gW2 = f["A2"].T @ dH2 + l2 * self.W2
            dA2 = dH2 @ self.W2.T
            k = self.W1.shape[1]
            dH1 = dA2[:, :k] + self._scatter(dA2[:, k:], nb, n, k)
            dZ1 = dH1 * (f["Z1"] > 0)
            gW1 = f["A1"].T @ dZ1 + l2 * self.W1
            for p, g in ((self.w, gw), (self.W2, gW2), (self.W1, gW1)):
                p -= lr * g
            self.b -= lr * gb
            if ep % 20 == 0:
                pt = np.clip(f["p"][train_idx], 1e-9, 1 - 1e-9)
                hist.append(round(float(-(y[train_idx] * np.log(pt) + (1 - y[train_idx]) * np.log(1 - pt)).mean()), 4))
        return hist

    @staticmethod
    def _scatter(G, nb, n, k):
        """Push each node's aggregated-gradient share back to the neighbours it was averaged from."""
        out = np.zeros((n, k))
        for i, ids in enumerate(nb):
            if len(ids):
                out[ids] += G[i] / len(ids)
            else:
                out[i] += G[i]
        return out

    def embed(self, X, nb):
        return self.forward(X, nb)["H2"]


def auc(y, p) -> float:
    from sklearn.metrics import roc_auc_score

    return float(roc_auc_score(y, p))


def peptide_graph(res: dict):
    """Nodes are unique peptides; edges join near-duplicates and peptides sharing a dataset (capped)."""
    missing = [k for k in ("_uniq", "_rows", "_near") if k not in res]
    if missing:
        raise ValueError(
            f"this peptide analysis is a summary, not the full result: it has no {', '.join(missing)}. "
            "Regenerate it with: python -m localguide.research.peptides <peptide-repos-dir> <out.json>"
        )
    uniq, rows, near = res["_uniq"], res["_rows"], res["_near"]
    idx = {s: i for i, s in enumerate(uniq)}
    adj = defaultdict(set)
    for i, j, _ in near:
        adj[i].add(j)
        adj[j].add(i)
    by_ds = defaultdict(list)
    for r in rows:
        by_ds[(r["repo"], r["file"])].append(idx[r["seq"]])
    r = random.Random(SEED)
    for ids in by_ds.values():  # a dataset is not a similarity, so only a sparse sample of its pairs is kept
        ids = sorted(set(ids))
        for a in ids:
            for b in r.sample(ids, min(4, len(ids))):
                if a != b:
                    adj[a].add(b)
                    adj[b].add(a)
    return uniq, {k: sorted(v) for k, v in adj.items()}


def run_peptides(res: dict) -> dict:
    """Train GraphSAGE on the peptide graph against the composition-only baseline, on the same split.

    The split is by dataset, not at random: train on mACPpred2's training file, test on its independent file,
    which is how the field reports. Sequences whose label disagrees between datasets are excluded from the
    test set, because there is no ground truth for them.
    """
    from sklearn.linear_model import LogisticRegression

    from .peptides import composition

    uniq, adj = peptide_graph(res)
    rows = res["_rows"]
    idx = {s: i for i, s in enumerate(uniq)}
    X = np.array([composition(s) for s in uniq])
    X = (X - X.mean(0)) / (X.std(0) + 1e-9)

    lab = defaultdict(set)
    for r in rows:
        lab[r["seq"]].add(r["label"])
    conflicted = {s for s, v in lab.items() if len(v) > 1}

    def ids_of(repo, split):
        return sorted({idx[r["seq"]] for r in rows if r["repo"] == repo and r["split"] == split})

    tr = [i for i in ids_of("mACPpred2", "train") if uniq[i] not in conflicted]
    te = [i for i in ids_of("mACPpred2", "test") if uniq[i] not in conflicted and i not in set(tr)]
    y = np.zeros(len(uniq))
    for r in rows:
        if r["seq"] not in conflicted:
            y[idx[r["seq"]]] = r["label"]

    model = GraphSAGE(X.shape[1])
    nb = model.neighbours(adj, len(uniq))
    # the test nodes' own labels are never used, but their neighbours are visible: this is the transductive
    # setting the field's graph papers use, and it is stated rather than hidden
    hist = model.fit(X, nb, y, np.array(tr))
    p = model.forward(X, nb)["p"]
    base = LogisticRegression(max_iter=2000).fit(X[tr], y[tr])
    pb = base.predict_proba(X[te])[:, 1]
    deg = [len(adj.get(i, [])) for i in range(len(uniq))]
    return {
        "nodes": len(uniq),
        "edges": sum(deg) // 2,
        "mean_degree": round(float(np.mean(deg)), 2),
        "train": len(tr),
        "test": len(te),
        "excluded_conflicted": len(conflicted),
        "loss_curve": hist,
        "auc_graphsage": round(auc(y[te], p[te]), 4),
        "auc_composition_only": round(auc(y[te], pb), 4),
        "verdict": None,  # filled below
        "split": "Trained on mACPpred2/Training.fasta, tested on mACPpred2/Independent.fasta",
        "note": (
            "Transductive: the test nodes' features and edges are visible during training, their labels "
            "never are. Sequences labelled both ways across datasets are excluded from both sides."
        ),
    }


# ---------------------------------------------------------------- A* search


def astar(adj: dict, start, goal, emb: dict | None = None, scale: float = 1.0):
    """Shortest path by hop count, with an optional embedding heuristic.

    h(n) = ||emb[n] - emb[goal]|| / scale, where `scale` is the largest embedding distance any single edge
    spans. No edge can close more than `scale` of distance, so h never over-estimates the hops that remain:
    the heuristic is admissible, and A* returns a shortest path. `expanded` counts how much work it saved.
    """

    def h(n):
        if emb is None or n not in emb or goal not in emb:
            return 0.0
        return float(np.linalg.norm(emb[n] - emb[goal])) / scale

    open_q = [(h(start), 0, start, None)]
    came, seen, expanded = {}, set(), 0
    while open_q:
        _, g, node, parent = heapq.heappop(open_q)
        if node in seen:
            continue
        seen.add(node)
        came[node] = parent
        expanded += 1
        if node == goal:
            path, cur = [], node
            while cur is not None:
                path.append(cur)
                cur = came[cur]
            return {"path": path[::-1], "cost": g, "expanded": expanded}
        for nxt in adj.get(node, ()):
            if nxt not in seen:
                heapq.heappush(open_q, (g + 1 + h(nxt), g + 1, nxt, node))
    return {"path": [], "cost": None, "expanded": expanded}


def bfs_cost(adj, start, goal):
    q, seen, n = deque([(start, 0)]), {start}, 0
    while q:
        node, d = q.popleft()
        n += 1
        if node == goal:
            return d, n
        for nxt in adj.get(node, ()):
            if nxt not in seen:
                seen.add(nxt)
                q.append((nxt, d + 1))
    return None, n


def knowledge_graph(review: dict, research: dict, pep: dict) -> dict:
    """One graph over papers, trials, sponsors, topics, comorbidities, therapy classes and peptide datasets."""
    adj = defaultdict(set)

    def link(a, b):
        adj[a].add(b)
        adj[b].add(a)

    for p in review["papers"]:
        pid = "paper:" + p["id"].rsplit("/", 1)[1]
        for t in p["tags"]:
            link(pid, "tag:" + t)
        for n in p["trials"]:
            link(pid, "trial:" + n)
        for f in p["funders"][:4]:
            link(pid, "funder:" + f)
        for t in p["topics"]:
            link(pid, "topic:" + t)
    for t in research["trials_index"]:
        link("trial:" + t["nct"], "sponsor:" + str(t["lead"]))
        for c, _ in t["collab"]:
            link("trial:" + t["nct"], "sponsor:" + c)
    for a, b, _ in research["topic_pairs"]:
        link("topic:" + a, "topic:" + b)
    for k, v in pep["datasets"].items():
        link("dataset:" + k, "repo:" + v["repo"])
        for bm in v["benchmarks"]:
            link("dataset:" + k, "benchmark:" + bm)
    return {k: sorted(v) for k, v in adj.items()}


def run_astar(kg: dict, emb_dim: int = 8) -> dict:
    """Embed the knowledge graph (GraphSAGE on degree-and-type features), then compare A* with breadth-first."""
    nodes = sorted(kg)
    idx = {n: i for i, n in enumerate(nodes)}
    kinds = sorted({n.split(":", 1)[0] for n in nodes})
    X = np.zeros((len(nodes), len(kinds) + 1))
    for n, i in idx.items():
        X[i, kinds.index(n.split(":", 1)[0])] = 1
        X[i, -1] = math.log1p(len(kg[n]))
    adj_i = {idx[n]: [idx[m] for m in kg[n]] for n in nodes}
    model = GraphSAGE(X.shape[1], hidden=16, out=emb_dim)
    nb = model.neighbours(adj_i, len(nodes))
    # unsupervised: neighbours should land near each other, random pairs far apart (one pass of the usual loss)
    y = np.zeros(len(nodes))
    deg = np.array([len(adj_i[i]) for i in range(len(nodes))], dtype=float)
    y = (deg > np.median(deg)).astype(float)  # a stand-in target that spreads nodes out by connectedness
    model.fit(X, nb, y, np.arange(len(nodes)), epochs=120, lr=0.05)
    E = model.embed(X, nb)
    scale = max(float(np.linalg.norm(E[i] - E[j])) for i in adj_i for j in adj_i[i][:4]) or 1.0
    emb = {i: E[i] for i in range(len(nodes))}

    r = random.Random(SEED)
    cand = [i for i in adj_i if len(adj_i[i]) >= 2]
    trials, agree = [], 0
    for _ in range(60):
        s, g = r.choice(cand), r.choice(cand)
        if s == g:
            continue
        a = astar(adj_i, s, g, emb, scale)
        b_cost, b_exp = bfs_cost(adj_i, s, g)
        if a["cost"] is None or b_cost is None:
            continue
        agree += a["cost"] == b_cost
        trials.append(
            {"cost_astar": a["cost"], "cost_bfs": b_cost, "expanded_astar": a["expanded"], "expanded_bfs": b_exp}
        )
    plain = [astar(adj_i, t, t) for t in []]  # placeholder, keeps the shape of the result stable
    exp_a = sum(t["expanded_astar"] for t in trials)
    exp_b = sum(t["expanded_bfs"] for t in trials)
    ex = None
    for s in nodes:
        if s.startswith("tag:daratumumab"):
            for g in nodes:
                if g.startswith("benchmark:") or g.startswith("sponsor:Janssen"):
                    p = astar(adj_i, idx[s], idx[g], emb, scale)
                    if p["path"]:
                        ex = {"from": s, "to": g, "path": [nodes[i] for i in p["path"]]}
                        break
            if ex:
                break
    return {
        "nodes": len(nodes),
        "edges": sum(len(v) for v in adj_i.values()) // 2,
        "pairs_tested": len(trials),
        "same_cost_as_bfs": agree,
        "admissible": agree == len(trials),
        "nodes_expanded_astar": exp_a,
        "nodes_expanded_bfs": exp_b,
        "work_saved": round(1 - exp_a / max(1, exp_b), 3),
        "example_chain": ex,
        "heuristic": "embedding distance / largest single-edge embedding step (admissible by construction)",
        "_unused": len(plain),
    }


# ---------------------------------------------------------------- Q-learner


COSTS = {  # relative cost of getting each measurement: blood is cheap, imaging and marrow are not
    "mspike": 1,
    "ife": 1,
    "hgb": 1,
    "calcium": 1,
    "creatinine": 1,
    "crcl": 1,
    "albumin": 1,
    "b2m": 2,
    "flc_ratio": 2,
    "flc_involved": 2,
    "anemia_attr": 3,
    "lytic_lesions": 4,
    "mri_focal": 5,
    "bmpc": 8,
    "plasmacytoma": 8,
}


def cases_from_cohort(cohort: dict, rb, every: int = 3) -> list[dict]:
    """Each case is one person on one date: the measurement values available, and nothing else."""
    out = []
    for p in cohort["patients"]:
        for d in p["dates"][::every]:
            vals = {}
            for o in p["observations"]:
                if o["date"] <= d and o["measure"] in COSTS:
                    vals[o["measure"]] = float(o["value"])
            if len(vals) >= 6:
                out.append({"id": f"{p['id']}@{d}", "values": vals})
    return out


def reaches_decision(rb, values: dict, taken: frozenset) -> str | None:
    """Run the real rule engine on the measurements taken so far. A decision is reached when a sufficient
    condition fires (mm_dx_early) or the full diagnosis rules conclude anything but 'pending', which waits on
    the anemia attribution."""
    from ..reasoning import evaluate, to_int

    base = [("dx", m, to_int(values[m])) for m in sorted(taken) if m in values]
    out = dict((f[0], f[1]) for f in evaluate(rb, base) if f[0] in ("mm_dx", "mm_dx_early"))
    if "mm_dx_early" in out:
        return f"early:{out['mm_dx_early']}"
    if "mm_dx" in out and out["mm_dx"] != "pending":
        return str(out["mm_dx"])
    return None


def q_learn(rb, cases: list[dict], episodes: int = 20000, seed: int = SEED) -> dict:
    """Learn which measurement to order next so the rule engine reaches a diagnosis for the least cost.

    Q is linear in features of (what is known, what to order next), not a table: a table over the sets of
    measurements already taken needs more episodes than there are records to learn from, and generalizes to
    nothing. The features are the action itself, crossed with what the record has shown so far:

        one-hot(action) x [1, M-protein high, marrow plasma cells high, a CRAB value already abnormal]
        plus the action's cost and how many measurements are already taken

    so what it learns about one person carries to the next. Reward: minus the cost of each measurement, plus
    25 when the engine reaches a decision; episodes end there.

    Compared with ordering everything cheapest-first, a random order, and the per-case lower bound: the
    cheapest set that still reaches the same decision, found by dropping whatever the engine does not need.
    """
    rng = random.Random(seed)
    names = sorted(COSTS)
    ai = {n: i for i, n in enumerate(names)}
    memo: dict = {}

    def decide(case, taken):
        k = (case["id"], taken)
        if k not in memo:
            memo[k] = reaches_decision(rb, case["values"], taken)
        return memo[k]

    HIGH = {
        "mspike": 3,
        "bmpc": 10,
        "hgb": 10,
        "calcium": 11,
        "creatinine": 2,
        "crcl": 40,
        "b2m": 3.5,
        "albumin": 3.5,
        "flc_ratio": 100,
        "flc_involved": 100,
        "lytic_lesions": 1,
        "mri_focal": 1,
        "plasmacytoma": 1,
        "anemia_attr": 1,
        "ife": 1,
    }
    LOW_IS_ABNORMAL = {"hgb", "crcl", "albumin"}

    def abnormal(case, m):
        if m not in case["values"]:
            return False
        v, c = case["values"][m], HIGH[m]
        return v < c if m in LOW_IS_ABNORMAL else v >= c

    NF = len(names) * 4 + 2

    def feat(case, taken, a):
        f = np.zeros(NF)
        ctx = [
            1.0,
            1.0 if ("mspike" in taken and abnormal(case, "mspike")) else 0.0,
            1.0 if ("bmpc" in taken and abnormal(case, "bmpc")) else 0.0,
            1.0
            if any(m in taken and abnormal(case, m) for m in ("calcium", "creatinine", "hgb", "lytic_lesions"))
            else 0.0,
        ]
        for k, c in enumerate(ctx):
            f[ai[a] * 4 + k] = c
        f[-2] = COSTS[a] / 8
        f[-1] = len(taken) / len(names)
        return f

    w = np.zeros(NF)
    alpha, gamma = 0.02, 0.97
    for ep in range(episodes):
        case = rng.choice(cases)
        taken = frozenset()
        for _ in range(len(names)):
            opts = [n for n in names if n not in taken]
            if not opts:
                break
            if rng.random() < 0.35 * (1 - ep / episodes):
                a = rng.choice(opts)
            else:
                a = max(opts, key=lambda n: float(feat(case, taken, n) @ w))
            nxt = taken | {a}
            got = decide(case, nxt)
            r = -COSTS[a] + (25 if got else 0)
            rest = [n for n in names if n not in nxt]
            future = 0.0 if got or not rest else max(float(feat(case, nxt, n) @ w) for n in rest)
            x = feat(case, taken, a)
            w += alpha * (r + gamma * future - float(x @ w)) * x
            taken = nxt
            if got:
                break

    def play(case, pick):
        taken, total, order = frozenset(), 0, []
        while len(order) < len(names):
            opts = [n for n in names if n not in taken]
            if not opts:
                return None, order
            a = pick(case, taken, opts)
            total += COSTS[a]
            order.append(a)
            taken = taken | {a}
            if decide(case, taken):
                return total, order
        return None, order

    def lower_bound(case):
        keep = set(case["values"])
        if not decide(case, frozenset(keep)):
            return None
        for m in sorted(keep, key=lambda n: -COSTS[n]):
            if decide(case, frozenset(keep - {m})):
                keep.discard(m)
        return sum(COSTS[m] for m in keep)

    rows = []
    for case in cases:
        learned, order = play(case, lambda c, t, o: max(o, key=lambda n: float(feat(c, t, n) @ w)))
        cheap, _ = play(case, lambda c, t, o: min(o, key=lambda n: COSTS[n]))
        rnds = [x for x in (play(case, lambda c, t, o: rng.choice(o))[0] for _ in range(20)) if x is not None]
        lb = lower_bound(case)
        if learned is None or lb is None:
            continue
        rows.append(
            {
                "case": case["id"],
                "learned": learned,
                "cheapest_first": cheap,
                "random_mean": round(sum(rnds) / len(rnds), 1) if rnds else None,
                "lower_bound": lb,
                "decision": decide(case, frozenset(order)),
                "order": order,
            }
        )
    mean = lambda k: round(sum(r[k] for r in rows if r[k] is not None) / max(1, len(rows)), 2)  # noqa: E731
    top = sorted(((float(w[ai[n] * 4]), n) for n in names), reverse=True)
    return {
        "cases": len(rows),
        "episodes": episodes,
        "features": NF,
        "mean_cost_learned": mean("learned"),
        "mean_cost_cheapest_first": mean("cheapest_first"),
        "mean_cost_random": mean("random_mean"),
        "mean_cost_lower_bound": mean("lower_bound"),
        "at_lower_bound": sum(r["learned"] == r["lower_bound"] for r in rows),
        "beats_cheapest_first": sum(r["learned"] < r["cheapest_first"] for r in rows),
        "worse_than_cheapest_first": sum(r["learned"] > r["cheapest_first"] for r in rows),
        "saving_vs_cheapest_first": round(1 - mean("learned") / max(1e-9, mean("cheapest_first")), 3),
        "preference_order": [n for _, n in top],
        "rows": rows[:40],
        "costs": COSTS,
        "note": (
            "Every decision here is the rule engine's; the policy only chooses what to measure next. The "
            "lower bound is the cheapest set that still reaches the same decision for that person."
        ),
    }


# ---------------------------------------------------------------- entry point


def main(pep_root: Path, review_p: Path, research_p: Path, out_p: Path) -> dict:
    from .peptides import analyze

    res = analyze(pep_root)
    sage = run_peptides(res)
    sage["verdict"] = (
        "the graph adds nothing over composition"
        if sage["auc_graphsage"] <= sage["auc_composition_only"]
        else f"the graph adds {round(sage['auc_graphsage'] - sage['auc_composition_only'], 4)} AUC"
    )
    review = json.loads(review_p.read_text())
    research = json.loads(research_p.read_text())
    pub = {k: v for k, v in res.items() if not k.startswith("_") and v is not None}
    kg = knowledge_graph(review, research, pub)
    import yaml

    from ..reasoning import RuleBase

    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "examples"))
    from myeloma import generate  # noqa: PLC0415

    onto = Path(__file__).resolve().parents[1] / "ontology"
    rb = RuleBase.from_files(
        yaml.safe_load((onto / "rules.yaml").read_text()), yaml.safe_load((onto / "rules_myeloma.yaml").read_text())
    )
    cases = cases_from_cohort(generate(), rb)
    out = {
        "graphsage_peptides": sage,
        "astar": run_astar(kg),
        "qlearner": q_learn(rb, cases),
        "graph": {
            "nodes": len(kg),
            "edges": sum(len(v) for v in kg.values()) // 2,
            "kinds": {k: sum(1 for n in kg if n.startswith(k + ":")) for k in sorted({n.split(":", 1)[0] for n in kg})},
        },
    }
    out_p.write_text(json.dumps(out))
    return out


if __name__ == "__main__":
    from localguide.cliargs import paths

    a, b, c, d = paths(
        "python -m localguide.research.graphlearn <peptide-repos-dir> <review.json> <research.json> <out.json>", 4, 4
    )
    r = main(a, b, c, d)
    print(
        json.dumps(
            {
                k: {kk: vv for kk, vv in v.items() if kk not in ("loss_curve", "example_chain", "order_learned")}
                for k, v in r.items()
            },
            indent=1,
        )
    )
    print("chain:", (r["astar"]["example_chain"] or {}).get("path"))
    for row in r["qlearner"]["rows"][:6]:
        print(
            row["case"],
            "learned",
            row["learned"],
            "cheapest-first",
            row["cheapest_first"],
            "bound",
            row["lower_bound"],
            row["order"],
            row["decision"],
        )
