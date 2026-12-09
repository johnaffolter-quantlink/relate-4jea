"""Validate patch6 on a COPY of a real store. Usage: python3 validate_real_store.py <copy.rl> [out.md]. Never pass the committed file: it writes."""

import json
import random
import sys
import time

import relate

from sovctx import bitemporal, hybrid2, rehearse, resolve2, trace
from sovctx.queries import QueryError, _qvec


def typo(s, rng, n=2):
    s = list(s)
    for _ in range(n):
        i = rng.randrange(len(s))
        if s[i].isalpha() and len(s) > 5:
            op = rng.choice("dsx")
            if op == "d":
                s.pop(i)
            elif op == "s" and i + 1 < len(s):
                s[i], s[i + 1] = s[i + 1], s[i]
            else:
                s[i] = "x"
    return "".join(s)


def resolution(c, rng, rounds=3):
    rows = c.execute("MATCH (s:Statute) WHERE s.aliases IS NOT NULL RETURN s.id AS id, s.aliases AS al").fetchall()
    tot = dict(queries=0, top1=0, match=0, match_wrong=0, review=0, review_has_truth=0, none=0, noparse=0)
    for _ in range(rounds):
        for r in rows:
            q = typo(rng.choice(r["al"]), rng)
            tot["queries"] += 1
            try:
                out = resolve2.resolve_fuzzy(c, q)["candidates"]
            except QueryError:
                tot["noparse"] += 1
                continue
            if not out:
                tot["none"] += 1
                continue
            top = out[0]
            tot["top1"] += top["id"] == r["id"]
            if top["band"] == "match":
                tot["match"] += 1
                tot["match_wrong"] += top["id"] != r["id"]
            else:
                tot["review"] += 1
                tot["review_has_truth"] += any(x["id"] == r["id"] for x in out)
    return tot


def main(path, out):
    c = relate.connect(path)
    rng = random.Random(11)
    res = {}
    trace.ensure_schema(c)
    sid = "validate"
    pairs = c.execute("MATCH (s:Statute)<-[:AMENDS]-(:Event) RETURN DISTINCT s.id AS id LIMIT 5").fetchall()
    for i, p in enumerate(pairs):
        trace.review(c, sid, f"is {p['id']} stale?", p["id"], "needs-info" if i % 2 else "confirmed", "validation run")
    res["trace"] = {
        "calls": len(trace.calls(c, sid, 50)),
        "lineage_first": trace.lineage(
            c,
            trace.calls(c, sid, 1)[0]
            and c.execute("MATCH (d:Disposition) RETURN d.id AS id LIMIT 1").fetchall()[0]["id"],
        ),
    }
    res["believed"] = [bitemporal.believed(c, pairs[0]["id"], t)["state"] for t in ("2000-01-01", "2100-01-01")]
    t = time.time()
    fp = rehearse.fingerprint(c)
    res["fingerprint"] = {
        "edges": len(fp["triples"]),
        "secs": round(time.time() - t, 2),
        "same_store": rehearse.compare(fp, rehearse.fingerprint(c))["verdict"],
    }
    # a bad migration: move every RESTS_ON edge of one statute to another target; counts stay equal
    a, ty, b = next(x for x in fp["triples"] if x[1] == "RESTS_ON")
    other = next(x for x in fp["triples"] if x[1] == "RESTS_ON" and x[2] != b)[2]
    c.execute("MATCH (x {id: $a})-[r:RESTS_ON]->(y {id: $b}) DELETE r", {"a": a, "b": b})
    c.execute("MATCH (x {id: $a}) MATCH (y {id: $o}) CREATE (x)-[:RESTS_ON]->(y)", {"a": a, "o": other})
    bad = rehearse.fingerprint(c)
    res["bad_migration"] = {
        "edge_counts_equal": bad["edges"] == fp["edges"],
        **{k: v for k, v in rehearse.compare(fp, bad).items() if k in ("verdict", "lost_edges", "gained_edges")},
    }
    rehearse.restore(c, fp, bad)
    res["restored_lost"] = rehearse.compare(fp, rehearse.fingerprint(c), may_add_types=("RESTS_ON",))["lost_edges"]
    res["resolution"] = resolution(c, rng)
    hybrid2.ensure_fulltext(c)
    time.sleep(0.3)
    qs = ["sales tax exemption groceries", "overtime pay employees", "eviction notice tenant"]
    res["hybrid"] = {}
    for q in qs:
        try:
            r = hybrid2.recall(c, q, k=5, vec=_qvec(c, q))["rows"]
            res["hybrid"][q] = [(x["id"], x["rrf"], x["amended_effective"]) for x in r[:3]]
        except Exception as e:  # report, do not hide
            res["hybrid"][q] = f"ERR {str(e)[:120]}"
    c.close()
    text = json.dumps(res, indent=1, default=str)
    open(out, "w").write("```json\n" + text + "\n```\n")
    print(text)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "/tmp/validation.md")
