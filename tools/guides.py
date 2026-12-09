"""Record or check the expected output of every cell in guides/*.json against the committed store.

python3 tools/guides.py record   # write each cell's expect from a read-only copy of store/sovctx.rl
python3 tools/guides.py check    # exit 1 when any cell's output differs from its expect
"""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
from pathlib import Path

import relate

ROOT = Path(__file__).resolve().parents[1]


def norm(v):
    return v if isinstance(v, (int, float, str, bool, type(None))) else str(v)


def run(conn, cypher, params):
    cur = conn.execute(cypher, params) if params else conn.execute(cypher)
    rows = cur.fetchall()
    cols = list(rows[0].keys()) if rows else []
    return {"columns": cols, "rows": [[norm(r[c]) for c in cols] for r in rows]}


def cells(g):
    g["verify"].setdefault("name", "verify")
    yield from g["cells"]
    yield g["verify"]


def main(mode: str) -> int:
    tmp = Path(tempfile.mkdtemp()) / "g.rl"
    shutil.copy(ROOT / "store/sovctx.rl", tmp)
    conn = relate.connect(str(tmp))
    bad = 0
    for f in sorted((ROOT / "guides").glob("*.json")):
        g = json.loads(f.read_text())
        for c in cells(g):
            out = run(conn, c["cypher"], {k: g["params"][k] for k in c.get("uses", [])})
            if mode == "record":
                c["expect"] = out
            elif c.get("expect") != out:
                bad += 1
                print(f"MISMATCH {f.name}:{c['name']}")
        if mode == "record":
            g["verify"].pop("name", None)
            f.write_text(json.dumps(g, indent=2, ensure_ascii=False) + "\n")
    conn.close()
    print("ok" if not bad else f"{bad} mismatches")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "check"))
