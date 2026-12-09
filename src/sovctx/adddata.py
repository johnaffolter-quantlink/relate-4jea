"""Add data at runtime: a pack directory or a CSV, loaded only if every gate passes.

    from sovctx import adddata
    rep = adddata.check_pack("harvest/packs/my-pack")              # gates only, writes nothing
    rep = adddata.add_pack(conn, "harvest/packs/my-pack")          # gates, then load; refuses on any failure
    d = adddata.csv_to_pack("people.csv", "out/", label="Firm", id_col="cik", id_prefix="sec", name_col="name",
                            source_id="my-csv", license="CC0-1.0", available_at="2026-12-09", vertical="finance")
    rep = adddata.add_pack(conn, d)

Gates (all must pass; the report lists every failure, not just the first):
  G1 files   nodes.jsonl present, every node has id + label, no duplicate ids with a different label
  G2 prov    every node has source_id + license; every edge has source_id, license, available_at (ISO date)
  G3 license pack.json allowed_licenses (if present) covers every license used
  G4 links   identity links (SAME_AS, ALIGNED_TO, PART_OF, OWNS_STAKE_IN, SURROGATE_FOR) pass links.yaml (no silent merge)
  G5 ends    every edge endpoint is in the pack or already in the store
  G6 clash   an id already in the store keeps its label (no relabeling by a new pack)
Loading is MERGE on id, so a replay changes nothing. Nodes get a `vertical` property from pack.json `domain`.
"""

from __future__ import annotations

import csv
import datetime as dt
import glob
import json
import re
from pathlib import Path

from . import links

_ID = re.compile(r"^[A-Za-z0-9_.\-]+:.+$")
_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
BATCH = 500


def _rows(d: Path, pat: str):
    for f in sorted(glob.glob(str(d / pat))):
        with open(f, encoding="utf-8") as fh:
            for ln in fh:
                if ln.strip():
                    yield json.loads(ln)


def _iso(s) -> bool:
    try:
        dt.date.fromisoformat(str(s)[:10])
        return len(str(s)) >= 10
    except ValueError:
        return False


def store_labels(conn, ids: list[str]) -> dict[str, str]:
    out = {}
    for i in range(0, len(ids), BATCH):
        for r in conn.execute(
            "MATCH (n) WHERE n.id IN $ids RETURN n.id AS id, labels(n)[0] AS l", {"ids": ids[i : i + BATCH]}
        ):
            out[r["id"]] = r["l"]
    return out


def check_pack(path, conn=None) -> dict:
    d = Path(path)
    fails: list[str] = []
    meta = json.loads((d / "pack.json").read_text()) if (d / "pack.json").exists() else {}
    nodes = list(_rows(d, "nodes*.jsonl"))
    edges = list(_rows(d, "edges*.jsonl"))
    if not nodes:
        fails.append("G1 no nodes.jsonl rows")
    lab: dict[str, str] = {}
    for n in nodes:
        if not n.get("id") or not n.get("label"):
            fails.append(f"G1 node without id/label: {str(n)[:80]}")
        elif not _IDENT.match(n["label"]):
            fails.append(f"G1 label {n['label']!r} is not a plain identifier")
        elif lab.setdefault(n["id"], n["label"]) != n["label"]:
            fails.append(f"G1 id {n['id']} used with two labels")
        for p in ("source_id", "license"):
            if not n.get(p):
                fails.append(f"G2 node {n.get('id')} missing {p}")
    for e in edges:
        if not (_IDENT.match(str(e.get("type", "")))):
            fails.append(f"G1 edge type {e.get('type')!r} is not a plain identifier")
        for p in ("source_id", "license"):
            if not e.get(p):
                fails.append(f"G2 edge {e.get('src')}->{e.get('dst')} missing {p}")
        if not _iso(e.get("available_at")):
            fails.append(f"G2 edge {e.get('src')}->{e.get('dst')} available_at not an ISO date")
    allowed = set(meta.get("allowed_licenses", []))
    if allowed:
        used = {x["license"] for x in [*nodes, *edges] if x.get("license")}
        if used - allowed:
            fails.append(f"G3 licenses outside allowed_licenses: {sorted(used - allowed)}")
    lk = links.check([d])
    fails += [f"G4 {k}: {why} ({tag})" for _, k, why, tag in lk["violations"]]
    ends = {x for e in edges for x in (e["src"], e["dst"])} - set(lab)
    store = store_labels(conn, sorted(set(lab) | ends)) if conn is not None else {}
    if conn is not None:
        fails += [f"G5 endpoint {x} not in pack or store" for x in sorted(ends - set(store))[:20]]
        fails += [
            f"G6 id {i} is {store[i]} in the store, {l} in the pack"
            for i, l in lab.items()
            if i in store and store[i] != l
        ][:20]
    return {
        "pack": d.name,
        "nodes": len(nodes),
        "edges": len(edges),
        "ok": not fails,
        "failures": fails,
        "warnings": lk["warnings"],
    }


def add_pack(conn, path, *, dry_run=False) -> dict:
    rep = check_pack(path, conn)
    if not rep["ok"] or dry_run:
        return {**rep, "loaded": False}
    d = Path(path)
    meta = json.loads((d / "pack.json").read_text()) if (d / "pack.json").exists() else {}
    vertical = meta.get("domain") if meta.get("domain") in ("law", "finance", "health", "geo", "agents") else None
    nodes = list(_rows(d, "nodes*.jsonl"))
    lab = {n["id"]: n["label"] for n in nodes}
    by_label: dict[str, list[dict]] = {}
    for n in nodes:
        props = {k: v for k, v in n.items() if k != "label" and isinstance(v, (str, int, float, bool))}
        if vertical:
            props.setdefault("vertical", vertical)
        by_label.setdefault(n["label"], []).append(props)
    for label, rows in by_label.items():
        for i in range(0, len(rows), BATCH):
            conn.execute(
                f"UNWIND $rows AS r MERGE (n:`{label}` {{id: r.id}}) SET n += r", {"rows": rows[i : i + BATCH]}
            )
    edges = list(_rows(d, "edges*.jsonl"))
    ends = sorted({x for e in edges for x in (e["src"], e["dst"])} - set(lab))
    lab.update(store_labels(conn, ends))
    groups: dict[tuple, list[dict]] = {}
    for e in edges:
        props = {
            k: v
            for k, v in e.items()
            if k not in ("src", "dst", "type", "available_at") and isinstance(v, (str, int, float, bool))
        }
        groups.setdefault((e["type"], lab[e["src"]], lab[e["dst"]]), []).append(
            {"s": e["src"], "d": e["dst"], "p": props, "at": str(e["available_at"])[:10]}
        )
    for (t, ls, ld), rows in groups.items():
        for i in range(0, len(rows), BATCH):
            conn.execute(
                f"UNWIND $rows AS r MATCH (a:`{ls}` {{id: r.s}}) MATCH (b:`{ld}` {{id: r.d}}) "
                f"MERGE (a)-[x:`{t}`]->(b) SET x += r.p, x.available_at = date(r.at)",
                {"rows": rows[i : i + BATCH]},
            )
    return {**rep, "loaded": True}


def csv_to_pack(
    src,
    out_dir,
    *,
    label,
    id_col,
    id_prefix,
    name_col=None,
    source_id,
    license,
    available_at,
    vertical=None,
    title=None,
) -> Path:
    """Turn a CSV into a pack directory (nodes only). Columns become string properties; empty cells are dropped."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    with open(src, newline="", encoding="utf-8") as fh, open(out / "nodes.jsonl", "w", encoding="utf-8") as w:
        for row in csv.DictReader(fh):
            if not row.get(id_col):
                continue
            n = {k: v for k, v in row.items() if v not in (None, "") and k != id_col}
            n.update(
                id=f"{id_prefix}:{row[id_col]}", label=label, source_id=source_id, license=license, as_of=available_at
            )
            if name_col and row.get(name_col):
                n["name"] = row[name_col]
            w.write(json.dumps(n, sort_keys=True) + "\n")
    (out / "pack.json").write_text(
        json.dumps(
            {
                "id": out.name,
                "version": "0.1.0",
                "built": dt.date.today().isoformat(),
                "domain": vertical or "all",
                "claim": title or f"{label} rows from {Path(src).name}",
                "allowed_licenses": [license],
                "sources": [{"name": source_id, "license": license}],
            },
            indent=1,
        )
    )
    return out
