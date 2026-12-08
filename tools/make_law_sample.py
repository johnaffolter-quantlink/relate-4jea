"""Sample the CC0 CAP opinions in an extraction-pipeline output into data/law/opinions-sample.jsonl (public-domain text only).

Usage: python3 tools/make_law_sample.py /path/to/legal-data/caselaw/opinions.jsonl [per_category]
Selection: per category, a seeded random sample (no preference for amended statutes, so the stale rate is the natural one); only cc0-1.0 opinions with >=1 statute.
"""

import collections
import json
import pathlib
import random
import sys

src = sys.argv[1]
per = int(sys.argv[2]) if len(sys.argv) > 2 else 110
import re

ROOT = pathlib.Path(__file__).resolve().parents[1]


def norm(c):
    return re.sub(r"\(.*$|,.*$", "", c).strip()


fin = set()
for f in (ROOT / "data" / "finance").glob("state-*.json"):
    j = json.load(open(f))
    for r in j.get("rates", []) + j.get("rules", []):
        fin.add(norm(r["cite"]))
extra = []
rnd = random.Random(7)
pool = collections.defaultdict(list)
for line in open(src):
    d = json.loads(line)
    if d.get("license") != "cc0-1.0" or not d.get("statutes") or not d.get("categories"):
        continue
    if any(norm(x["canonical"]) in fin for x in d["statutes"]) and len(extra) < 40:
        extra.append(d)
    amended = bool(d["status_signals"].get("statute_amended_after_decision"))
    pool[d["categories"][0]].append((False, rnd.random(), d))  # unbiased: base rate of amended statutes is preserved
out = []
for cat, rows in pool.items():
    rows.sort(key=lambda r: (r[0], r[1]))
    out += [r[2] for r in rows[:per]]
seen = {o["doc_id"] for o in out}
out += [d for d in extra if d["doc_id"] not in seen]
dst = pathlib.Path(__file__).resolve().parents[1] / "data" / "law" / "opinions-sample.jsonl"
with open(dst, "w") as f:
    for d in out:
        keep = {
            k: d[k]
            for k in (
                "doc_id",
                "title",
                "jurisdiction",
                "court",
                "decided",
                "categories",
                "court_level",
                "url",
                "license",
                "source",
            )
        }
        keep["holding"] = (d.get("holding_spans") or [{"text": ""}])[0]["text"][:300]
        keep["amended_after"] = d["status_signals"].get("statute_amended_after_decision") or {}
        keep["statutes"] = [
            {
                "canonical": s["canonical"],
                "interprets": bool(s.get("interprets")),
                "mentions": s.get("mentions", 0),
                "doc_id": s.get("doc_id"),
                "kg_node": s.get("kg_node"),
            }
            for s in d["statutes"][:6]
        ]
        f.write(json.dumps(keep) + "\n")
print(len(out), "opinions ->", dst)
