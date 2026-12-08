"""Multi-agent demo: N agent threads (one connection each) write findings to the same single-file store.

A .rl file admits one open at a time; open_store queues the agents with bounded retry, and each note is one
transaction, so no write is lost. Verifies note count == agents * notes_each. Run on a scratch copy.
"""

from __future__ import annotations

import argparse
import shutil
import tempfile
import threading
import time
from pathlib import Path

from . import queries as q
from .db import open_store

DEFAULT_DB = Path(__file__).resolve().parents[2] / "store" / "sovctx.rl"


def agent(db, name, targets, n, errors):
    try:
        for i in range(n):
            with open_store(db, attempts=400) as c:
                c.autocommit = False
                q.remember(c, targets[i % len(targets)], f"{name} finding {i}", name)
                c.commit()
    except Exception as e:
        errors.append(f"{name}: {e}")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(DEFAULT_DB))
    ap.add_argument("--agents", type=int, default=4)
    ap.add_argument("--notes", type=int, default=5)
    a = ap.parse_args(argv)
    tmp = Path(tempfile.mkdtemp()) / "agents.rl"
    shutil.copy(a.db, tmp)
    targets = ["claim:proofdemo:thm2", "claim:costlemmas:H-E4", "dataset:example-data-v0.1"]
    errors: list = []
    t0 = time.time()
    ths = [threading.Thread(target=agent, args=(tmp, f"agent-{i}", targets, a.notes, errors)) for i in range(a.agents)]
    [t.start() for t in ths]
    [t.join() for t in ths]
    with open_store(tmp) as c:
        total = q.run(c, "MATCH (n:Note) RETURN count(n) AS n")["rows"][0]["n"]
        per = q.run(c, "MATCH (n:Note) RETURN n.author AS agent, count(*) AS notes ORDER BY agent")["rows"]
    print(
        f"agents={a.agents} notes_each={a.notes} expected={a.agents * a.notes} stored={total} errors={len(errors)} seconds={time.time() - t0:.1f}"
    )
    print(per)
    for e in errors:
        print("ERR", e)
    return 0 if total == a.agents * a.notes and not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
