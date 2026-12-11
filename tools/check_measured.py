"""Every number on docs/MEASURED.md must appear in the record it cites.

A line `<!-- measured: <record-id> -->` opens a block; the numbers up to the next such line (or the end) must each occur in
that record's `shown` strings. Exit 1 on a number with no record, an unknown record id, or a record whose store hash is stale.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "src"))
from sovctx import integrity  # noqa: E402

NUM = re.compile(r"\d[\d,]*\.?\d*")


def check(page: Path, records: Path, store: Path) -> list[str]:
    errors, rec, shown = [], None, ""
    for n, line in enumerate(page.read_text(encoding="utf-8").splitlines(), 1):
        m = re.match(r"<!--\s*measured:\s*(\S+)\s*-->", line)
        if m:
            f = records / f"{m.group(1)}.json"
            if not f.exists():
                errors.append(f"line {n}: no record {m.group(1)}")
                rec = None
                continue
            rec = json.loads(f.read_text())
            shown = " ".join(str(v) for v in rec["shown"].values())
            if rec.get("store_sha256_16") != integrity.store_hash(store):
                errors.append(f"line {n}: record {rec['id']} was taken on a different store")
            continue
        if line.startswith("<!--") or not NUM.search(line):
            continue
        for num in NUM.findall(line):
            if rec is None:
                errors.append(f"line {n}: number {num} before any measured block")
            elif num.rstrip(".,") not in shown:
                errors.append(f"line {n}: {num} is not in record {rec['id']}")
    return errors


if __name__ == "__main__":
    errs = check(REPO / "docs" / "MEASURED.md", REPO / "docs" / "measured", REPO / "store" / "sovctx.rl")
    print("\n".join(errs) or "ok")
    sys.exit(1 if errs else 0)
