"""Round-trip check: export the Relate store to Cypher, load it into a local Neo4j 5.9+, run the same questions in both engines, compare.

Needs a running Neo4j (auth disabled or NEO4J_USER/NEO4J_PASSWORD) and cypher-shell on PATH or in NEO4J_HOME/bin.
   python3 tools/verify_neo4j.py [--db store/sovctx.rl] [--wipe]
Writes demo/neo4j-verify.txt. Exit 0 only if every comparison matches.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import relate  # noqa: E402

from sovctx import queries as q  # noqa: E402

CHECKS = [
    ("nodes", "MATCH (n) WHERE NOT n:Meta RETURN count(n) AS v"),
    ("relationships", "MATCH ()-[r]->() RETURN count(r) AS v"),
    ("stale RESTS_ON edges", "MATCH ()-[r:RESTS_ON {stale: true}]->() RETURN count(r) AS v"),
    ("review-flagged edges", "MATCH ()-[r:RESTS_ON {review: true}]->() RETURN count(r) AS v"),
    (
        "QPP reach of Tex. Tax Code 151.051 (1..4 hops, distinct)",
        "MATCH (d) (()-[r:RESTS_ON]->()){1,4} (t:Statute {id: 'statute:Tex. Tax Code § 151.051'}) RETURN count(DISTINCT d) AS v",
    ),
    (
        "QPP stale-through-fresh nodes",
        "MATCH (x) (()-[r:RESTS_ON WHERE r.stale IS NULL]->()){0,3} ()-[s:RESTS_ON {stale: true}]->(z) RETURN count(DISTINCT x) AS v",
    ),
    (
        "events in the 24 months before 2026-11-20",
        "MATCH (e:Event {precision: 'day'}) WHERE e.start_d >= date('2026-11-20') - duration('P24M') RETURN count(e) AS v",
    ),
    (
        "decisions decided by 2015-01-01 resting on Tex. Tax Code 151.051",
        "MATCH (o:Opinion)-[:RESTS_ON]->(:Statute {id: 'statute:Tex. Tax Code § 151.051'}) WHERE o.decided_d <= date('2015-01-01') RETURN count(o) AS v",
    ),
    (
        "counties within 120 km of Austin",
        "MATCH (j:Jurisdiction {level: 'county'}) WHERE point.distance(j.loc, point({latitude: 30.2672, longitude: -97.7431})) < 120000 RETURN count(j) AS v",
    ),
    (
        "counties whose GEOID starts with their state GEOID",
        "MATCH (c:Jurisdiction {level: 'county'})-[:PART_OF]->(s:Jurisdiction) WHERE c.geoid STARTS WITH s.geoid RETURN count(c) AS v",
    ),
    ("statutes aligned to an authority", "MATCH (:Statute)-[:ALIGNED_TO]->(a:Authority) RETURN count(a) AS v"),
]


def shell(cypher: str, shell_bin: str) -> str:
    env = dict(os.environ)
    r = subprocess.run(
        [shell_bin, "--format", "plain"], input=cypher, capture_output=True, text=True, env=env, timeout=1800
    )
    if r.returncode:
        raise SystemExit(f"cypher-shell failed: {r.stderr[:600]}")
    return r.stdout


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(ROOT / "store" / "sovctx.rl"))
    ap.add_argument("--wipe", action="store_true", help="delete everything in the target Neo4j first")
    a = ap.parse_args()
    shell_bin = (
        next(
            (str(Path(os.environ["NEO4J_HOME"]) / "bin" / "cypher-shell")) for _ in [0] if os.environ.get("NEO4J_HOME")
        )
        if os.environ.get("NEO4J_HOME")
        else "cypher-shell"
    )
    conn = relate.connect(a.db, read_only=True)
    out = ROOT / "demo" / "neo4j-export.cypher"
    info = q.neo4j_cypher(conn, out)
    lines = [f"export: {info['statements']} statements -> {out.name}"]
    if a.wipe:
        shell("MATCH (n) DETACH DELETE n;", shell_bin)
    shell(out.read_text(), shell_bin)
    ok = True
    for name, cy in CHECKS:
        rv = next(iter(conn.execute(cy))).data()["v"]
        nv = int(shell(cy + ";", shell_bin).split()[-1])
        same = rv == nv
        ok &= same
        lines.append(f"{'MATCH   ' if same else 'MISMATCH'}  {name}: relate={rv} neo4j={nv}")
    ver = shell("CALL dbms.components() YIELD name, versions RETURN name, versions[0] AS v;", shell_bin).split("\n")[
        -2:
    ]
    lines.append("neo4j: " + " ".join(ver).strip())
    lines.append("RESULT: " + ("all comparisons match" if ok else "MISMATCH, see above"))
    text = "\n".join(lines)
    (ROOT / "demo" / "neo4j-verify.txt").write_text(text + "\n")
    out.unlink()
    print(text)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
