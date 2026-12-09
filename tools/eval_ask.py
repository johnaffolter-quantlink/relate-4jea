"""Held-out-by-construction check of the Ask pipeline against graph truth (no model).
For N statutes with amendments and decisions, ask 'Which decisions rely on <alias> and were they outdated?' with an alias spelling the
resolver was not tuned on, and compare the returned decisions and amendments with a direct traversal. Measures citation resolution + hop
correctness, not language understanding. Run on a COPY of the store.   python3 tools/eval_ask.py STORE.rl [N]"""

import json
import random
import sys

import relate

sys.path.insert(0, __file__.rsplit("/tools/", 1)[0] + "/src")
from sovctx import ctxask  # noqa: E402

path, n = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 100
c = relate.connect(path)
ctxask.ensure_indexes(c)
rows = c.execute(
    "MATCH (s:Statute)<-[:AMENDS]-(e:Event) WITH s, count(e) AS k WHERE k >= 2 AND size(s.aliases) >= 3 "
    "MATCH (s)<-[:RESTS_ON]-(o:Opinion) WITH s, count(o) AS d WHERE d >= 2 RETURN s.id AS id, s.aliases AS al ORDER BY id"
).fetchall()
random.Random(11).shuffle(rows)
ok_anchor = ok_dec = ok_am = tot = 0
miss = []
for r in rows[:n]:
    alias = random.Random(r["id"]).choice([a for a in r["al"] if a != r["id"]])
    res = ctxask.ask(c, f"Which decisions rely on {alias} and were they outdated by an amendment?", per_anchor=6)
    tot += 1
    a = res["anchors"][0] if res["anchors"] else {}
    if a.get("id") != r["id"]:
        miss.append({"want": r["id"], "alias": alias, "got": a.get("id")})
        continue
    ok_anchor += 1
    ev = res["evidence"][0]
    t_dec = [
        x["id"]
        for x in c.execute(
            "MATCH (:Statute {id:$i})<-[:RESTS_ON]-(o:Opinion) RETURN o.id AS id ORDER BY o.decided_d DESC, o.id LIMIT 6",
            {"i": r["id"]},
        ).fetchall()
    ]
    t_am = [
        x["id"]
        for x in c.execute(
            "MATCH (:Statute {id:$i})<-[:AMENDS]-(e:Event) RETURN e.id AS id ORDER BY e.start_d DESC, e.id LIMIT 6",
            {"i": r["id"]},
        ).fetchall()
    ]
    ok_dec += [d["opinion"] for d in ev.get("decisions", [])] == t_dec
    ok_am += [d["event"] for d in ev.get("amendments", [])] == t_am
print(
    json.dumps(
        {
            "questions": tot,
            "anchor_top1": round(ok_anchor / tot, 4),
            "decisions_exact": round(ok_dec / max(ok_anchor, 1), 4),
            "amendments_exact": round(ok_am / max(ok_anchor, 1), 4),
            "misses": miss[:8],
        },
        indent=1,
    )
)
