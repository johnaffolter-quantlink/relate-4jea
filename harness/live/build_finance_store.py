"""Scratch store for the live run: committed corpus + finance packs (8-K 4.02 non-reliance 2024 and 2025, FinQA-on-non-reliable-10-K,
Exhibit 21 subsidiaries, CFR events). Writes only to --out. Usage: python3 live/build_finance_store.py --out /tmp/fin.rl"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

H = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(H / "src"))
from sovharness.codemode import SOVCTX_SRC  # noqa: E402

sys.path.insert(0, str(SOVCTX_SRC))
os.environ.setdefault("SOVCTX_EMBED", "hash")

import relate  # noqa: E402

from sovctx import importer  # noqa: E402
from sovctx.cli import build  # noqa: E402

ROOT = SOVCTX_SRC.parent
PACKS = [
    ("meta-model", ROOT / "packs"),
    ("finance-cfr-events", ROOT / "packs"),
    ("finance-sec-nonreliance", ROOT / "packs"),
    ("finance-finqa-stale", ROOT / "packs"),
    ("finance-sec-nonreliance-2025", ROOT.parent / "harvest" / "packs"),
    ("finance-exhibit21-subsidiaries", ROOT.parent / "harvest" / "packs"),
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="/tmp/sovctx-finance.rl")
    a = ap.parse_args()
    if Path(a.out).exists():
        Path(a.out).unlink()
    t = time.time()
    build(Path(a.out), ROOT / "corpus")
    conn = relate.connect(a.out)
    for name, base in PACKS:
        d = base / name
        if not d.exists():
            print(f"{name}: missing, skipped")
            continue
        r = importer.load_pack(conn, d, True, None, None)
        print(f"{name}: nodes={r['nodes']} edges={r['edges']} skipped={r.get('edges_skipped_missing_endpoint')}")
    n = conn.execute("MATCH (n) RETURN count(n) AS n").fetchall()[0]
    print("store:", a.out, dict(n) if hasattr(n, "keys") else n, f"{time.time() - t:.0f}s")
    conn.close()


if __name__ == "__main__":
    main()
