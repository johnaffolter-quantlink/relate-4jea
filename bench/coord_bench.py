"""Multi-agent collision benchmark on a scratch copy of the store. Deterministic (fixed seeds). Prints JSON.

Three agents each take B root causes to review/edit from the same agenda.
  none   : each agent picks independently from the top WINDOW of the agenda (seeded), no coordination.
  leases : same picks, but each is claimed first (`coord.claim`, kind=edit); a refused claim means pick the next one.
  plan   : `coord.plan` splits the agenda into disjoint units.
Measured: tool calls, root causes taken twice, flagged decisions touched by more than one agent, unique flags covered.
Run: PYTHONPATH=src python3 bench/coord_bench.py [--seeds 20]
"""

from __future__ import annotations

import argparse
import json
import random
import shutil
import tempfile
from pathlib import Path

import relate

from sovctx import coord
from sovctx import reason as R

AGENTS = ["a1", "a2", "a3"]
B, WINDOW = 8, 14


def _flags(conn):
    subj = {}
    for d in R.derive(conn, "law"):
        subj.setdefault(d["support"], set()).add(d["subject"])
    return subj


def _score(taken: dict, subj: dict, calls: int, refused: int = 0):
    touched: dict = {}
    for a, rcs in taken.items():
        for rc in rcs:
            for s in subj.get(rc, ()):
                touched.setdefault(s, set()).add(a)
    allrc = [rc for rcs in taken.values() for rc in rcs]
    return {
        "tool_calls": calls,
        "refused_claims": refused,
        "root_causes_taken": len(allrc),
        "root_causes_twice": len(allrc) - len(set(allrc)),
        "decisions_touched_by_2plus_agents": sum(1 for v in touched.values() if len(v) > 1),
        "unique_decisions_covered": len(touched),
    }


def run(seed: int, store: Path):
    tmp = Path(tempfile.mkdtemp()) / "s.rl"
    shutil.copy(store, tmp)
    conn = relate.connect(str(tmp))
    try:
        groups = [g["root_cause"] for g in R.triage(conn, "law", 10**6)["groups"]]
        subj = _flags(conn)
        rng = random.Random(seed)
        prefs = {a: rng.sample(groups[:WINDOW], WINDOW) + groups[WINDOW : WINDOW + 40] for a in AGENTS}
        none = {a: prefs[a][:B] for a in AGENTS}
        res = {"none": _score(none, subj, calls=0)}
        pl = coord.plan(conn, AGENTS, "law", limit=B * len(AGENTS))
        planned = {a: [s["target"] for u in v["units"] for s in u["order"]][:B] for a, v in pl["agents"].items()}
        res["plan"] = _score(planned, subj, calls=1)
        taken = {a: [] for a in AGENTS}
        calls = refused = 0
        for _ in range(B):
            for a in AGENTS:
                for rc in prefs[a]:
                    if rc in taken[a] or any(rc in t for t in taken.values()):
                        continue
                    calls += 1
                    if coord.claim(conn, a, rc, "edit", "bench")["granted"]:
                        taken[a].append(rc)
                        break
                    refused += 1
        res["leases"] = _score(taken, subj, calls, refused)
        return res
    finally:
        conn.close()
        shutil.rmtree(tmp.parent, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=20)
    ap.add_argument("--store", default="store/sovctx.rl")
    a = ap.parse_args()
    runs = [run(s, Path(a.store)) for s in range(a.seeds)]
    out = {"seeds": a.seeds, "agents": len(AGENTS), "tasks_per_agent": B, "window": WINDOW}
    for arm in ("none", "leases", "plan"):
        keys = runs[0][arm].keys()
        out[arm] = {k: round(sum(r[arm][k] for r in runs) / len(runs), 2) for k in keys}
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
