"""Replay: change impact you can prove (Texas sales tax, 11 -> 12 -> 11).

Works on a scratch copy of store/sovctx.rl; the committed store is never written.
  direct lookup   -> dependents one hop away
  traversal       -> everything that rests on it, any depth
  cut one edge    -> the downstream computation drops out, the node stays
Run: python3 tools/replay_texas.py   (exit 1 if any number differs)
"""

import os
import shutil
import sys
import tempfile

sys.path[:0] = [os.path.join(os.path.dirname(__file__), "..", "src")]
from sovctx.db import open_store

STORE = os.path.join(os.path.dirname(__file__), "..", "store", "sovctx.rl")
STATUTE = "statute:Tex. Tax Code § 151.051"
CALC, RULE = "calc:salestax-return:US-TX", "rule:salestax-rate:US-TX"


def replay(store=STORE):
    tmp = tempfile.mkdtemp()
    p = os.path.join(tmp, "scratch.rl")
    shutil.copy(store, p)
    try:
        with open_store(p) as c:
            cur = c.cursor()

            def one(s, **k):
                cur.execute(s, k)
                return cur.fetchall()[0]["n"]

            def direct():
                return one("MATCH (x)-[:RESTS_ON]->(t {id:$i}) RETURN count(DISTINCT x) AS n", i=STATUTE)

            def deep():
                return one("MATCH (x)-[:RESTS_ON*1..8]->(t {id:$i}) RETURN count(DISTINCT x) AS n", i=STATUTE)

            out = [direct(), deep()]
            cur.execute("MATCH (a {id:$a})-[r:RESTS_ON]->(b {id:$b}) DELETE r", {"a": CALC, "b": RULE})
            out.append(deep())
            out.append(one("MATCH (x {id:$a}) RETURN count(x) AS n", a=CALC))
            return out
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    d, t, cut, kept = replay()
    print(f"direct lookup            {d}   (expected 11)")
    print(f"traversal                {t}   (expected 12: one more, a downstream computation)")
    print(f"after cutting 1 edge     {cut}   (expected 11)")
    print(f"computation node kept    {kept}    (expected 1)")
    ok = (d, t, cut, kept) == (11, 12, 11, 1)
    print("OK" if ok else "MISMATCH")
    sys.exit(0 if ok else 1)
