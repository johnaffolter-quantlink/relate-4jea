"""Migration rehearsal for pack loads (Relate cookbook: migration-rehearsal).

Counts can all match while links are destroyed, so the fingerprint is per edge: one (source id, type, target id) triple per relationship.
Fingerprint before a pack loads, declare what the load may add, compare after. Any lost triple fails the verdict. Kept as JSON, not as nodes: nothing to clean up in the store.
"""

from __future__ import annotations

import hashlib
import json


def fingerprint(conn):
    nodes = {r["l"]: r["n"] for r in conn.execute("MATCH (n) RETURN labels(n)[0] AS l, count(*) AS n").fetchall()}
    triples = [
        [r["a"], r["t"], r["b"]]
        for r in conn.execute(
            "MATCH (a)-[r]->(b) RETURN coalesce(a.id, elementId(a)) AS a, type(r) AS t, coalesce(b.id, elementId(b)) AS b ORDER BY a, t, b"
        ).fetchall()
    ]
    by_type = {}
    for a, t, b in triples:
        by_type.setdefault(t, []).append(f"{a}\x1f{b}")
    digest = {t: hashlib.sha256("\n".join(v).encode()).hexdigest()[:16] for t, v in by_type.items()}
    return {"nodes": nodes, "edges": {t: len(v) for t, v in by_type.items()}, "digest": digest, "triples": triples}


def compare(before, after, may_add_labels=(), may_add_types=()):
    """PASS when nothing was lost and everything new is declared. Returns the evidence either way."""
    b, a = {tuple(t) for t in before["triples"]}, {tuple(t) for t in after["triples"]}
    lost, gained = sorted(b - a), sorted(a - b)
    undeclared = sorted({t for _, t, _ in gained} - set(may_add_types))
    lost_nodes = {
        k: before["nodes"][k] - after["nodes"].get(k, 0)
        for k in before["nodes"]
        if after["nodes"].get(k, 0) < before["nodes"][k]
    }
    new_labels = sorted(set(after["nodes"]) - set(before["nodes"]) - set(may_add_labels))
    ok = not (lost or lost_nodes or undeclared or new_labels)
    return {
        "verdict": "PASS" if ok else "FAIL",
        "lost_edges": len(lost),
        "lost_sample": lost[:5],
        "lost_nodes": lost_nodes,
        "undeclared_edge_types": undeclared,
        "undeclared_labels": new_labels,
        "gained_edges": len(gained),
    }


def restore(conn, before, after):
    """Recreate lost links from the fingerprint, guarded so a rerun is a no-op."""
    lost = sorted({tuple(t) for t in before["triples"]} - {tuple(t) for t in after["triples"]})
    for a, t, b in lost:
        if not t.replace("_", "").isalnum():
            raise ValueError(f"unsafe relationship type {t!r}")
        conn.execute(
            f"MATCH (x {{id: $a}}) MATCH (y {{id: $b}}) WHERE NOT EXISTS {{ (x)-[:{t}]->(y) }} CREATE (x)-[:{t}]->(y)",
            {"a": a, "b": b},
        )
    return len(lost)


def dump(fp, path):
    with open(path, "w") as f:
        json.dump(fp, f, sort_keys=True)
