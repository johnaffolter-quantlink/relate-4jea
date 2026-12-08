"""Bounded self-improvement loop for the reasoner, with Self-Improvement Memory (SIM; Yu et al. 2026, arXiv:2611.18856).
Run: python3 tools/improve.py [--db store/sovctx.rl] [--apply].

Each round: (1) audit facts for contradictions, (2) read Disposition labels (confirmed=1, dismissed=0) from people and non-model agents,
(3) for each recurring problem in sim.PROBLEMS, search a small fixed grid of ITS parameters on a train fold, skipping candidates SIM says were
already rejected under the same evidence, (4) accept a candidate only if it beats the current parameters on a held-out fold by MIN_GAIN, with at
least MIN_LABELS labels. Every edit, accepted or not, is written to the graph with rationale, prediction, observation and evaluation context, and
appended to improve/ledger.jsonl. Accepted parameters go to improve/params.json with the previous values kept for rollback.
The loop never edits facts, never widens its grid, and never trains on model-authored verdicts.
"""

from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from sovctx import reason as R  # noqa: E402
from sovctx import sim
from sovctx.db import open_store  # noqa: E402

MIN_LABELS, MIN_GAIN, MIN_HELD = 20, 0.02, 5
GRID = {
    "w_decision": [0.3, 0.45, 0.6, 0.8, 1.0],
    "w_review": [0.4, 0.5, 0.7],
    "decay": [0.5, 0.7, 0.9],
    "threshold": [0.0, 0.4, 0.55, 0.7, 0.9],
}


def fold(subject):
    return int(hashlib.sha256(subject.encode()).hexdigest(), 16) % 3  # 0,1 train; 2 held out


def f1(prm, items, labels):
    pred = {d["subject"] for d in R.derive_from(items, prm)}
    tp = sum(1 for s in pred if labels.get(s) == 1)
    fp = sum(1 for s in pred if labels.get(s) == 0)
    fn = sum(1 for s, y in labels.items() if y == 1 and s not in pred)
    return 0.0 if tp == 0 else 2 * tp / (2 * tp + fp + fn)


def precision_by_basis(items, labels):
    out = {}
    for d in items:
        y = labels.get(d["subject"])
        if y is None or d["hops"] != 0:
            continue
        n, k = out.get(d["basis"], (0, 0))
        out[d["basis"]] = (n + 1, k + y)
    return {b: {"n": n, "confirmed_share": round(k / n, 3)} for b, (n, k) in out.items()}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(ROOT / "store" / "sovctx.rl"))
    ap.add_argument("--apply", action="store_true", help="write accepted parameters to the params file")
    ap.add_argument("--params-file", default=str(R.PARAMS_FILE))
    ap.add_argument("--ledger", default=str(ROOT / "improve" / "ledger.jsonl"))
    a = ap.parse_args(argv)
    params_file, ledger = Path(a.params_file), Path(a.ledger)
    with open_store(a.db) as conn:
        audit = R.audit(conn)
        raw = R.derive(conn, prm={**R.DEFAULTS, "threshold": -1})
        disp = [d for d in R._dispositions(conn) if not str(d["author"]).startswith("model:")]
        last = {}
        for d in disp:
            last[d["target"]] = 1 if d["verdict"] == "confirmed" else 0 if d["verdict"] == "dismissed" else None
        labels = {k: v for k, v in last.items() if v is not None}
        ev_hash = hashlib.sha256(json.dumps(sorted(labels.items())).encode()).hexdigest()[:12]
        if params_file.exists():
            cur = {**R.DEFAULTS, **json.loads(params_file.read_text()).get("params", {})}
        else:
            cur = dict(R.DEFAULTS)
        before_all = dict(cur)
        rec = {
            "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "audit": {f["check"]: f["count"] for f in audit["findings"]},
            "labels": len(labels),
            "eval_hash": ev_hash,
            "current": cur,
            "edits": [],
        }
        if len(labels) < MIN_LABELS:
            why = f"{len(labels)} labels < {MIN_LABELS}; add verdicts with `sovctx review` or the sovctx_review tool"
            eid = sim.record(
                conn,
                "insufficient-labels",
                cur,
                cur,
                "no-change",
                why,
                {"gain": None},
                {"labels": len(labels)},
                {"eval_hash": ev_hash, "labels": len(labels), "min_labels": MIN_LABELS},
            )
            rec.update(decision="no change", why=why)
            rec["edits"].append({"edit": eid, "problem": "insufficient-labels", "status": "no-change"})
        else:
            train = {s: y for s, y in labels.items() if fold(s) != 2}
            held = {s: y for s, y in labels.items() if fold(s) == 2}
            pb = precision_by_basis(raw, labels)
            ctx = {
                "eval_hash": ev_hash,
                "labels": len(labels),
                "train_n": len(train),
                "held_n": len(held),
                "precision_by_basis": pb,
                "reasoner": "reason.py R1-R3",
            }
            accepted_any = False
            for problem, meta in sim.PROBLEMS.items():
                names = list(meta["params"])
                if not names:
                    continue
                best, bs = dict(cur), f1(cur, raw, train)
                base_train, skipped = bs, 0
                for vals in itertools.product(*[GRID[n] for n in names]):
                    c = {**cur, **dict(zip(names, vals))}
                    if c == cur:
                        continue
                    if sim.seen_rejected(conn, problem, json.dumps(c, sort_keys=True), ev_hash):
                        skipped += 1
                        continue
                    sc = f1(c, raw, train)
                    if sc > bs + 1e-9:
                        best, bs = c, sc
                if best == cur:
                    continue
                hb, ha = f1(cur, raw, held), f1(best, raw, held)
                ok = ha - hb >= MIN_GAIN and len(held) >= MIN_HELD
                changed = {n: (cur[n], best[n]) for n in names if cur[n] != best[n]}
                rationale = (
                    f"Confirmed share by basis in recorded verdicts: {json.dumps(pb)}. Changing {changed} raises train F1 from {base_train:.3f} to {bs:.3f}; "
                    f"{skipped} candidate(s) skipped because SIM holds a rejection under the same evidence."
                )
                eid = sim.record(
                    conn,
                    problem,
                    cur,
                    best,
                    "accepted" if ok else "rejected",
                    rationale,
                    {"gain": round(bs - base_train, 4)},
                    {
                        "gain": round(ha - hb, 4),
                        "held_f1_before": round(hb, 4),
                        "held_f1_after": round(ha, 4),
                        "held_n": len(held),
                    },
                    ctx,
                )
                rec["edits"].append(
                    {
                        "edit": eid,
                        "problem": problem,
                        "status": "accepted" if ok else "rejected",
                        "changed": changed,
                        "predicted_gain": round(bs - base_train, 4),
                        "observed_gain": round(ha - hb, 4),
                    }
                )
                if ok:
                    cur, accepted_any = best, True
            rec["decision"] = "accept" if accepted_any else "no change"
            rec["candidate"] = cur
            if accepted_any and a.apply:
                params_file.parent.mkdir(exist_ok=True)
                params_file.write_text(
                    json.dumps({"params": cur, "previous": before_all, "accepted_at": rec["at"]}, indent=1)
                )
    ledger.parent.mkdir(exist_ok=True)
    with open(ledger, "a") as f:
        f.write(json.dumps(rec) + "\n")
    print(json.dumps(rec, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
