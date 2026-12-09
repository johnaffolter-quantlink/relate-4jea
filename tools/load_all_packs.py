"""Build a scratch store with every data pack in packs/ and run each pack's demo query in Relate.

The committed store carries an applied graph type that pins relationship endpoint labels, and Relate cannot relax it,
so packs with new labels load into a fresh build instead:
    python3 tools/load_all_packs.py --out /tmp/union.rl            # about 1 min (hash embeddings)
Prints one line per pack: nodes, edges, edges skipped (endpoint absent), demo-query rows.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("SOVCTX_EMBED", "hash")

import relate  # noqa: E402

from sovctx import importer  # noqa: E402
from sovctx.cli import build  # noqa: E402

ORDER = [
    "meta-model",
    "health-retractions",
    "finance-cfr-events",
    "finance-sec-nonreliance",
    "finance-finqa-stale",
    "law-forms-intent",
    "law-forms-gapfill",
    "health-clinvar-nutrigen",
    # added in the consolidation pass; order matters only where noted in harvest/HANDOFF.md
    "law-forms-ca-wide",  # after law-forms-intent
    "law-ca-history",
    "law-ca-bills",
    "law-federal-regs",
    "law-federal-crossstate",
    "finance-sec-nonreliance-2025",
    "finance-usaspending-defaults",
    "finance-affiliates",
    "finance-holders-13f",  # after finance-affiliates: managers join its 13D/13G filers on sec:cik
    "health-trials-footing",
    "geo-census-counties",  # before geo-hazards
    "geo-hazards",
    "concepts-regimes",
    "cross-domain-links",  # last: links nodes from the packs above
]
STALE = {"health-retractions": ("health", "b.retracted = true AND r.cited_before_retraction = true")}
EXTRA_QUERY = {
    "health-clinvar-nutrigen": "MATCH (p)-[r:RESTS_ON {stale: true}]->(v) RETURN labels(v)[0] AS target, count(r) AS stale_edges ORDER BY stale_edges DESC LIMIT 5"
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="/tmp/sovctx-union.rl")
    a = ap.parse_args()
    build(Path(a.out), ROOT / "corpus")
    conn = relate.connect(a.out)
    for p in ORDER:
        t = time.time()
        dom, sw = STALE.get(p, (None, None))
        r = importer.load_pack(conn, ROOT / "packs" / p, True, dom, sw)
        q = json.loads((ROOT / "packs" / p / "pack.json").read_text()).get("query") or EXTRA_QUERY.get(p)
        rows = len(conn.execute(q).fetchall()) if q else "-"
        print(
            f"{p}: nodes={r['nodes']} edges={r['edges']} skipped={r['edges_skipped_missing_endpoint']} demo_query_rows={rows} ({time.time() - t:.1f}s)"
        )
    n = conn.execute("MATCH (n) RETURN count(n) AS n").fetchall()[0]
    e = conn.execute("MATCH ()-[r]->() RETURN count(r) AS n").fetchall()[0]
    print("union store:", n, e)
    conn.close()


if __name__ == "__main__":
    main()
