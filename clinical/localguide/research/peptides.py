"""Anti-cancer peptide (ACP) benchmarks: parse the public repositories' datasets, then check what the
reported numbers rest on.

The field's models are trained and tested on a small set of legacy benchmarks that were pooled and re-split
many times. mACPpred2's own FASTA headers record which legacy benchmark each sequence came from, which makes
the following checkable rather than a matter of opinion:

  duplicates     the same sequence more than once inside one dataset
  leakage        a sequence in a model's test set that is also in its own training set
  cross-repo     a sequence in repo A's test set that is in repo B's training set
  conflicts      the same sequence labelled anticancer in one dataset and not in another
  near-duplicates  pairs at or above an identity cut (default 0.9), the usual CD-HIT threshold in this field
  baseline       how far amino-acid composition alone separates the labels, as the bar a model must clear

Identity here is 1 - (edit distance / longer length), computed in C over pairs that share enough 3-mers. That
is not CD-HIT's local alignment; it is close enough to flag a benchmark and is stated wherever it is shown.
"""

from __future__ import annotations

import ctypes
import json
import re
import subprocess
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

from ..stable import top

AA = "ACDEFGHIKLMNPQRSTVWY"
# repo -> (label, how its files are read). Splits are named as the repo names them.
REPOS = {
    "mACPpred2": {
        "title": "mACPpred 2.0: stacked deep learning for anticancer peptide prediction",
        "url": "https://github.com/nhattruongpham/mACPpred2",
        "files": [("data/Training.fasta", "train"), ("data/Independent.fasta", "test")],
    },
    "CNBT-ACPred": {
        "title": "CNBT-ACPred: three-channel CNN/BiLSTM/transformer ACP predictor",
        "url": "https://github.com/leleshidawang/CNBT-ACPred",
        "files": [("Train_datasets_final.fasta", "train"), ("Independent test dataset.fasta", "test")],
    },
    "Multimodal-Feature-Fusion-Network-for-Anticancer-Peptide-Prediction": {
        "title": "MFF-ACP: multimodal feature fusion for ACP prediction",
        "url": "https://github.com/Yuong0528/Multimodal-Feature-Fusion-Network-for-Anticancer-Peptide-Prediction",
        "files": [
            ("data/ACP740.csv", "benchmark"),
            ("data/ACPMain.csv", "benchmark"),
            ("data/ACPAlternate.csv", "benchmark"),
            ("data/DeepGram.csv", "benchmark"),
        ],
    },
}
POS = re.compile(r"positive|^>?1\b|\|1\|", re.I)

C_SRC = r"""
#include <stdlib.h>
#include <string.h>
// edit distance between two sequences, two rows only
int ed(const char *a, int la, const char *b, int lb, int cap) {
    if (abs(la - lb) > cap) return cap + 1;
    int *prev = malloc((lb + 1) * sizeof(int)), *cur = malloc((lb + 1) * sizeof(int)), best;
    for (int j = 0; j <= lb; j++) prev[j] = j;
    for (int i = 1; i <= la; i++) {
        cur[0] = i; best = i;
        for (int j = 1; j <= lb; j++) {
            int sub = prev[j - 1] + (a[i - 1] != b[j - 1]);
            int del = prev[j] + 1, ins = cur[j - 1] + 1;
            int v = sub < del ? sub : del; v = v < ins ? v : ins;
            cur[j] = v; if (v < best) best = v;
        }
        if (best > cap) { free(prev); free(cur); return cap + 1; }
        int *t = prev; prev = cur; cur = t;
    }
    int r = prev[lb]; free(prev); free(cur); return r;
}
// pairs: flat array of 2*n indices; seqs: concatenated, offs/lens describe them.
// writes identity*10000 into out, one per pair
void batch(const char *seqs, const int *offs, const int *lens, const int *pairs, int npairs,
           double thresh, int *out) {
    for (int k = 0; k < npairs; k++) {
        int i = pairs[2 * k], j = pairs[2 * k + 1];
        int la = lens[i], lb = lens[j], mx = la > lb ? la : lb;
        int cap = (int)((1.0 - thresh) * mx) + 1;
        int d = ed(seqs + offs[i], la, seqs + offs[j], lb, cap);
        out[k] = d > cap ? -1 : (int)(10000.0 * (1.0 - (double)d / mx));
    }
}
"""


def _lib():
    d = Path(tempfile.mkdtemp())
    (d / "e.c").write_text(C_SRC)
    subprocess.run(
        ["gcc", "-O3", "-march=native", "-shared", "-fPIC", "-o", str(d / "e.so"), str(d / "e.c")],
        check=True,
        capture_output=True,
    )
    lib = ctypes.CDLL(str(d / "e.so"))
    lib.batch.argtypes = [
        ctypes.c_char_p,
        ctypes.POINTER(ctypes.c_int),
        ctypes.POINTER(ctypes.c_int),
        ctypes.POINTER(ctypes.c_int),
        ctypes.c_int,
        ctypes.c_double,
        ctypes.POINTER(ctypes.c_int),
    ]
    return lib


def read_fasta(p: Path):
    name, buf = None, []
    for line in p.read_text(errors="replace").splitlines():
        if line.startswith(">"):
            if name is not None:
                yield name, "".join(buf)
            name, buf = line[1:].strip(), []
        else:
            buf.append(line.strip())
    if name is not None:
        yield name, "".join(buf)


def clean(s: str) -> str:
    return "".join(c for c in s.upper() if c in AA)


def load(root: Path) -> tuple[list[dict], dict]:
    """Every sequence record across the cloned repositories, with its repo, file, split and label."""
    rows, log = [], Counter()
    for repo, spec in REPOS.items():
        for rel, split in spec["files"]:
            p = root / repo / rel
            if not p.exists():
                log[f"{repo}/{rel}: not found"] += 1
                continue
            if p.suffix == ".csv":
                lines = p.read_text().splitlines()
                head = lines[0].lower().split(",")
                si, li = head.index("sequence"), head.index("label")
                items = [
                    (f"{p.stem}_{n}", r.split(",")[si], r.split(",")[li]) for n, r in enumerate(lines[1:]) if "," in r
                ]
                recs = [(nm, sq, lab.strip() in ("1", "1.0")) for nm, sq, lab in items]
            else:
                recs = [(nm, sq, bool(POS.search(nm))) for nm, sq in read_fasta(p)]
            for name, seq, pos in recs:
                s = clean(seq)
                if not s:
                    log[f"{repo}/{rel}: empty or non-standard sequence, dropped"] += 1
                    continue
                m = re.search(r"(?:Positive|Negative)_(?:Train|Test)_(.+?)_?\d*$", name)
                rows.append(
                    {
                        "repo": repo,
                        "file": rel,
                        "split": split,
                        "label": int(pos),
                        "seq": s,
                        "name": name,
                        "benchmark": m.group(1) if m else None,
                    }
                )
                log[f"{repo}/{rel}: kept"] += 1
    return rows, dict(sorted(log.items()))


def kmer_pairs(seqs: list[str], k: int = 3, share: int = 4) -> list[tuple[int, int]]:
    """Candidate pairs: sequences sharing at least `share` distinct k-mers (a prefilter, not the test)."""
    idx = defaultdict(list)
    for i, s in enumerate(seqs):
        for km in {s[j : j + k] for j in range(len(s) - k + 1)}:
            idx[km].append(i)
    cnt = Counter()
    for ids in idx.values():
        if len(ids) > 400:  # a k-mer in hundreds of peptides says nothing; skip it
            continue
        for a in range(len(ids)):
            for b in range(a + 1, len(ids)):
                cnt[(ids[a], ids[b])] += 1
    # Sorted, not in the order the counter happens to hold them. The k-mers of a sequence are collected in a
    # set, so the order they are inserted into the index changes with the hash seed, and that order reached
    # the output: two runs of this pipeline produced the same 699 near-duplicate pairs in different orders,
    # and so two different files.
    return sorted(p for p, n in cnt.items() if n >= share)


def near_duplicates(seqs: list[str], thresh: float = 0.9) -> list[tuple[int, int, float]]:
    pairs = kmer_pairs(seqs)
    if not pairs:
        return []
    blob = "".join(seqs).encode()
    offs, lens, o = [], [], 0
    for s in seqs:
        offs.append(o)
        lens.append(len(s))
        o += len(s)
    ci = ctypes.c_int
    flat = [x for p in pairs for x in p]
    out = (ci * len(pairs))()
    _lib().batch(
        blob, (ci * len(offs))(*offs), (ci * len(lens))(*lens), (ci * len(flat))(*flat), len(pairs), thresh, out
    )
    return [(pairs[k][0], pairs[k][1], out[k] / 10000) for k in range(len(pairs)) if out[k] >= thresh * 10000]


def composition(s: str):
    import numpy as np

    v = np.zeros(len(AA) + 1)
    for c in s:
        v[AA.index(c)] += 1
    v[: len(AA)] /= max(1, len(s))
    v[len(AA)] = len(s) / 50
    return v


def baseline(rows: list[dict], seed: int = 11) -> dict:
    """How far amino-acid composition and length alone separate the labels, per benchmark and pooled.
    A model that does not beat this is not learning anything a count of letters does not already give."""
    import numpy as np
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import roc_auc_score
    from sklearn.model_selection import StratifiedKFold, cross_val_predict

    out = {}
    groups = defaultdict(list)
    for r in rows:
        groups[(r["repo"], r["file"])].append(r)
    groups[("pooled", "all unique sequences")] = _dedup(rows)
    for (repo, f), rs in sorted(groups.items()):
        y = np.array([r["label"] for r in rs])
        if len(set(y)) < 2 or len(y) < 40:
            continue
        X = np.array([composition(r["seq"]) for r in rs])
        m = LogisticRegression(max_iter=2000, C=1.0)
        cv = StratifiedKFold(5, shuffle=True, random_state=seed)
        p = cross_val_predict(m, X, y, cv=cv, method="predict_proba")[:, 1]
        lo = np.array([len(r["seq"]) for r in rs], dtype=float)
        out[f"{repo}/{f}"] = {
            "n": len(y),
            "positives": int(y.sum()),
            "auc_composition": round(float(roc_auc_score(y, p)), 4),
            "auc_length_only": round(float(max(roc_auc_score(y, lo), roc_auc_score(y, -lo))), 4),
            "median_length": {"positive": float(np.median(lo[y == 1])), "negative": float(np.median(lo[y == 0]))},
        }
    return out


def _dedup(rows):
    seen, out = set(), []
    for r in rows:
        if r["seq"] not in seen:
            seen.add(r["seq"])
            out.append(r)
    return out


def analyze(root: Path, thresh: float = 0.9) -> dict:
    rows, log = load(root)
    if not rows:
        raise ValueError(
            f"no peptide records under {root}. This argument is the directory the benchmark repositories "
            "were cloned into, each with its own fasta or csv files, not a file produced by an earlier "
            "stage. Passing a peptides.json here left every later step with an empty feature matrix and "
            "failed several frames away from the cause."
        )
    by_seq = defaultdict(list)
    for r in rows:
        by_seq[r["seq"]].append(r)
    uniq = sorted(by_seq)
    idx = {s: i for i, s in enumerate(uniq)}

    dsets = defaultdict(list)
    for r in rows:
        dsets[(r["repo"], r["file"], r["split"])].append(r)
    datasets = {}
    for (repo, f, split), rs in sorted(dsets.items()):
        c = Counter(r["seq"] for r in rs)
        datasets[f"{repo}/{f}"] = {
            "repo": repo,
            "split": split,
            "records": len(rs),
            "unique": len(c),
            "duplicates": sum(n - 1 for n in c.values()),
            "positives": sum(r["label"] for r in rs),
            "benchmarks": dict(top(Counter(r["benchmark"] for r in rs if r["benchmark"]), 12)),
            "median_length": sorted(len(r["seq"]) for r in rs)[len(rs) // 2],
        }

    def setof(repo, split):
        return {r["seq"] for r in rows if r["repo"] == repo and r["split"] == split}

    repos = sorted({r["repo"] for r in rows})
    leakage = []
    for repo in repos:
        tr, te = setof(repo, "train"), setof(repo, "test")
        if tr and te:
            both = tr & te
            leakage.append(
                {
                    "repo": repo,
                    "train": len(tr),
                    "test": len(te),
                    "in_both": len(both),
                    "share_of_test": round(len(both) / len(te), 4),
                    "examples": sorted(both)[:5],
                }
            )
    cross = []
    for a in repos:
        for b in repos:
            if a == b:
                continue
            te, tr = setof(a, "test"), setof(b, "train") | setof(b, "benchmark")
            if te and tr:
                both = te & tr
                cross.append(
                    {
                        "test_repo": a,
                        "train_repo": b,
                        "test_n": len(te),
                        "overlap": len(both),
                        "share_of_test": round(len(both) / len(te), 4),
                    }
                )
    conflicts = []
    for s, rs in by_seq.items():
        labs = {r["label"] for r in rs}
        if len(labs) > 1:
            conflicts.append(
                {
                    "seq": s,
                    "length": len(s),
                    "positive_in": sorted({f"{r['repo']}/{r['file']}" for r in rs if r["label"]}),
                    "negative_in": sorted({f"{r['repo']}/{r['file']}" for r in rs if not r["label"]}),
                }
            )
    conflicts.sort(key=lambda c: -len(c["positive_in"]) - len(c["negative_in"]))

    nd = near_duplicates(uniq, thresh)
    near = []
    for repo in repos:
        tr, te = setof(repo, "train"), setof(repo, "test")
        if not (tr and te):
            continue
        hit = set()
        for i, j, sim in nd:
            a, b = uniq[i], uniq[j]
            if (a in tr and b in te) or (b in tr and a in te):
                hit.add(b if b in te else a)
        near.append(
            {
                "repo": repo,
                "test": len(te),
                "test_near_a_training_sequence": len(hit),
                "share": round(len(hit) / len(te), 4),
                "threshold": thresh,
            }
        )
    return {
        "source": "public GitHub repositories cloned read-only; see repos for licences",
        "repos": {k: {"title": v["title"], "url": v["url"]} for k, v in REPOS.items()},
        "parsing": log,
        "records": len(rows),
        "unique_sequences": len(uniq),
        "datasets": datasets,
        "leakage": leakage,
        "cross_repo": cross,
        "label_conflicts": {"count": len(conflicts), "examples": conflicts[:12]},
        "near_duplicate_leakage": near,
        "near_duplicate_pairs": len(nd),
        "baseline": baseline(rows),
        "identity_note": (
            "identity = 1 - edit distance / longer length, over pairs sharing at least 4 distinct "
            "3-mers; an approximation of the CD-HIT local-alignment identity this field uses"
        ),
        "index": {"sequences": uniq, "of": {s: [f"{r['repo']}/{r['file']}" for r in by_seq[s]] for s in uniq}}
        if False
        else None,
        "_rows": rows,
        "_uniq": uniq,
        "_idx": idx,
        "_near": nd,
    }


if __name__ == "__main__":
    from localguide.cliargs import paths

    repos, out = paths("python -m localguide.research.peptides <peptide-repos-dir> <out.json>", 2, 2)
    res = analyze(repos)
    # The whole result is written, private keys included. They hold the sequences, the unique list and the
    # near-duplicate pairs, which is what the next stage in the pipeline reads; writing only the summary
    # produced a file that graphlearn opened and then failed inside, far from the cause.
    out.write_text(json.dumps(res))
    pub = {k: v for k, v in res.items() if not k.startswith("_") and v is not None}
    print(
        json.dumps(
            {k: pub[k] for k in ("records", "unique_sequences", "leakage", "near_duplicate_leakage", "cross_repo")},
            indent=1,
        )
    )
    print(json.dumps(pub["baseline"], indent=1))
    print("label conflicts:", pub["label_conflicts"]["count"])


# --------------------------------------------------- is the benchmark sound?


def _fasta(path: Path) -> list[tuple[str, str]]:
    out, head, seq = [], None, ""
    for line in Path(path).read_text().splitlines():
        line = line.strip()
        if line.startswith(">"):
            if head is not None:
                out.append((head, seq))
            head, seq = line[1:], ""
        else:
            seq += line
    if head is not None:
        out.append((head, seq))
    return [(h, clean(s)) for h, s in out if clean(s)]


def _source(head: str) -> str:
    """The dataset a record was taken from, as the header records it."""
    import re

    return re.sub(r"_\d+$", "", head.split("_", 2)[-1]) if "_" in head else head


def integrity(train: Path, test: Path) -> dict:
    """Ask whether a train/test pair can measure what it is taken to measure.

    A held-out set is meant to be a fresh sample of the same population. Three things say it is not, and all
    three are read straight off the files rather than inferred from a model:

      concentration   how much of the positive class comes from a single upstream dataset
      shift           whether the two splits' positives have the same length distribution
      shortcut        what a rule using nothing but sequence length scores on the held-out set

    The last number is the one that matters. If a ruler outscores a model trained properly on the training
    data, then a reported accuracy on this set does not separate having learned the biology from having
    keyed on an artifact, and selecting a model against the set rewards the artifact.
    """
    import numpy as np

    out = {}
    for name, path in (("train", train), ("test", test)):
        recs = _fasta(path)
        pos = [(h, s) for h, s in recs if h.lower().startswith("positive")]
        neg = [(h, s) for h, s in recs if not h.lower().startswith("positive")]
        srcs: dict[str, int] = {}
        for h, _ in pos:
            srcs[_source(h)] = srcs.get(_source(h), 0) + 1
        top = max(srcs.items(), key=lambda kv: kv[1]) if srcs else ("", 0)
        out[name] = {
            "n": len(recs),
            "positives": len(pos),
            "negatives": len(neg),
            "median_length_positive": float(np.median([len(s) for _, s in pos])) if pos else 0.0,
            "median_length_negative": float(np.median([len(s) for _, s in neg])) if neg else 0.0,
            "positive_sources": len(srcs),
            "largest_source": top[0],
            "largest_source_share": top[1] / max(len(pos), 1),
            "sources": dict(sorted(srcs.items(), key=lambda kv: -kv[1])),
            "_recs": recs,
        }

    te = out["test"].pop("_recs")
    out["train"].pop("_recs")
    y = np.array([float(h.lower().startswith("positive")) for h, _ in te])
    lens = np.array([float(len(s)) for _, s in te])
    from .graphlearn import auc

    out["shortcut"] = {
        "length_auc": max(auc(y, lens), auc(y, -lens)),
        "best_threshold_rule": max(
            ({"cut": c, "accuracy": float(((lens <= c).astype(float) == y).mean())} for c in range(4, 50)),
            key=lambda d: d["accuracy"],
        ),
    }
    out["shift"] = {
        "positive_length_train": out["train"]["median_length_positive"],
        "positive_length_test": out["test"]["median_length_positive"],
        "same_population": abs(out["train"]["median_length_positive"] - out["test"]["median_length_positive"]) <= 3,
    }
    return out
