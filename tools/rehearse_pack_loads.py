"""Rehearse every pack load of tools/load_all_packs.py: fingerprint before and after each pack, PASS only if no existing edge or node is lost.
Usage (from sovctx/): python3 <patch6>/tools/rehearse_pack_loads.py --out /tmp/rehearse.rl   (about 1 minute, hash embeddings)
A pack may add labels and edge types; it may never remove or rewire what is already there."""

import argparse
import os
import sys
from pathlib import Path

ROOT = Path.cwd()
sys.path.insert(
    0, os.environ.get("SOVCTX_SRC", str(ROOT / "src"))
)  # set SOVCTX_SRC to a dir holding sovctx with patch6 applied
os.environ.setdefault("SOVCTX_EMBED", "hash")

import relate  # noqa: E402

from sovctx import importer, rehearse  # noqa: E402
from sovctx.cli import build  # noqa: E402

ORDER = [  # same order and stale rules as tools/load_all_packs.py
    "meta-model",
    "health-retractions",
    "finance-cfr-events",
    "finance-sec-nonreliance",
    "finance-finqa-stale",
    "law-forms-intent",
    "law-forms-gapfill",
    "health-clinvar-nutrigen",
]
STALE = {"health-retractions": ("health", "b.retracted = true AND r.cited_before_retraction = true")}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="/tmp/rehearse.rl")
    a = ap.parse_args()
    build(Path(a.out), ROOT / "corpus")
    conn = relate.connect(a.out)
    bad = 0
    for p in ORDER:
        before = rehearse.fingerprint(conn)
        dom, sw = STALE.get(p, (None, None))
        importer.load_pack(conn, ROOT / "packs" / p, True, dom, sw)
        after = rehearse.fingerprint(conn)
        v = rehearse.compare(before, after, may_add_labels=set(after["nodes"]), may_add_types=set(after["edges"]))
        bad += v["verdict"] != "PASS"
        print(
            f"{p}: {v['verdict']} lost_edges={v['lost_edges']} lost_nodes={v['lost_nodes']} gained_edges={v['gained_edges']}"
        )
    conn.close()
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
