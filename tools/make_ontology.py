"""Generate the Ontology Graph Spec (Neo4j, schema 1.1.0) for the store from the data itself, then optionally store and apply it.

   python3 tools/make_ontology.py                 # write ontology/sovctx.ogs.yaml from store/sovctx.rl (read-only)
   python3 tools/make_ontology.py --apply         # also db.ontology.set + db.ontology.apply on the store (preview feature, needs RELATE_PREVIEW=ontology)

Rules, so the spec stays true to the data: every label gets `id` as its key; a property is listed only when every sampled value has one scalar
type (STRING, INTEGER, FLOAT, BOOLEAN); lists, vectors, points and dates are left out of the type constraints; a relationship type is declared
only when it always joins the same two labels (RESTS_ON and a few others join several pairs and are described in prose instead).
After `apply`, Relate enforces the keys and types: a node without an id is rejected by the engine, not by our loader.
"""

from __future__ import annotations

import argparse
import collections
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("RELATE_PREVIEW", "ontology")
import relate  # noqa: E402

from sovctx import queries as q  # noqa: E402

SCHEMA = "https://neo4j.com/docs/ontology-graph-spec/1.1.0/schema.json"
SCALAR = {str: "STRING", bool: "BOOLEAN", int: "INTEGER", float: "FLOAT"}


def build(conn):
    nodes, pair = {}, collections.defaultdict(set)
    for lab in q.LABELS:
        if lab == "Meta":
            continue
        rows = q.run(conn, f"MATCH (n:{lab}) RETURN properties(n) AS p LIMIT 400", limit=400)["rows"]
        if not rows:
            continue
        types = collections.defaultdict(set)
        for r in rows:
            for k, v in r["p"].items():
                types[k].add(SCALAR.get(type(v), "OTHER"))
        props = {"id": {"type": "STRING", "key": True}}
        for k, t in sorted(types.items()):
            if k != "id" and len(t) == 1 and "OTHER" not in t:
                props[k] = {"type": next(iter(t))}
        nodes[lab] = {
            "label": lab,
            "description": q.LABEL_DOC.get(lab, f"{lab} nodes in the sovctx graph")
            if hasattr(q, "LABEL_DOC")
            else f"{lab} nodes",
            "properties": props,
        }
    for r in q.run(
        conn, "MATCH (a)-[r]->(b) RETURN type(r) AS t, labels(a)[0] AS a, labels(b)[0] AS b, count(*) AS n", limit=10**5
    )["rows"]:
        if r["a"] in nodes and r["b"] in nodes:
            pair[r["t"]].add((r["a"], r["b"]))
    rels = {
        t: {"type": t, "from": {"node": next(iter(p))[0]}, "to": {"node": next(iter(p))[1]}}
        for t, p in pair.items()
        if len(p) == 1
    }
    multi = sorted(t for t, p in pair.items() if len(p) > 1)
    return nodes, rels, multi


def to_yaml(nodes, rels, multi):
    L = [
        f"schema: {SCHEMA}",
        "id: sovctx",
        'version: "1"',
        "description: >-",
        "  Context graph of what rests on what. Dependents point to their support with RESTS_ON (stale and review flags on the edge).",
        "  Law, finance, health and proofs share the structure. RESTS_ON, IN_JURISDICTION and a few other relationship types join several label pairs,",
        f"  so they are not declared here: {', '.join(multi)}.",
        "nodes:",
    ]
    for lab, n in nodes.items():
        L += [f"  {lab}:", f"    label: {lab}", f"    description: {n['description']}", "    properties:"]
        for k, v in n["properties"].items():
            L.append(f"      {k}: {{type: {v['type']}{', key: true' if v.get('key') else ''}}}")
    L.append("relationships:")
    for t, r in rels.items():
        L += [
            f"  {t}:",
            f"    type: {t}",
            f"    from: {{node: {r['from']['node']}}}",
            f"    to: {{node: {r['to']['node']}}}",
        ]
    return "\n".join(L) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(ROOT / "store" / "sovctx.rl"))
    ap.add_argument("--out", default=str(ROOT / "ontology" / "sovctx.ogs.yaml"))
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    conn = relate.connect(a.db, read_only=not a.apply) if True else None
    try:
        nodes, rels, multi = build(conn)
        text = to_yaml(nodes, rels, multi)
        Path(a.out).write_text(text)
        print(
            f"wrote {a.out}: {len(nodes)} labels, {len(rels)} relationship types declared, {len(multi)} described in prose"
        )
        if a.apply:
            conn.execute("CALL db.ontology.set($o)", {"o": text})
            conn.execute("CALL db.ontology.apply()")
            print("stored and applied as the graph type")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
