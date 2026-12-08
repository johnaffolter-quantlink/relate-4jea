"""Documented import path: drop in a CSV/JSONL/JSON source, map it with a small YAML file, align citations, sync idempotently.

Mapping file (YAML):
  source: memos.csv            # path relative to the mapping file; .csv, .jsonl or .json (list of objects)
  label: Memo                  # node label to MERGE
  id: "memo:{memo_id}"         # id template over source columns
  props: {title: title, date: date}   # node property <- column
  date_props: [date]           # columns stored as typed dates (ISO yyyy-mm-dd)
  rests_on:                    # optional: align citations to existing Statute nodes
    column: cites              # column holding one or more citations
    sep: ";"
    rel: RESTS_ON
  stale_from: date             # optional: flag RESTS_ON edges whose statute has an amendment event after this date column
  domain: law                  # optional: domain tag so the reasoner and views group the nodes
  links:                       # optional: plain edges to existing nodes by id template
    - {rel: ABOUT, to: "project:{project}"}
Rules: MERGE on id (ON CREATE sets props, ON MATCH fills only missing props), every node and edge gets `prov` = "import:<source>",
one Run node records counts, nothing is written unless apply=True, and unmatched citations are reported, never guessed.
"""

from __future__ import annotations

import csv
import datetime as dt
import json
import re
from pathlib import Path

import yaml

from .align import canon_key

_IDENT = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")


def _rows(path: Path):
    if path.suffix == ".csv":
        with path.open(newline="", encoding="utf-8") as f:
            yield from csv.DictReader(f)
    elif path.suffix == ".jsonl":
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                yield json.loads(line)
    elif path.suffix == ".json":
        yield from json.loads(path.read_text(encoding="utf-8"))
    else:
        raise ValueError(f"unsupported source type {path.suffix}; use .csv, .jsonl or .json")


def _fmt(tpl: str, row: dict) -> str:
    return re.sub(r"\{(\w+)\}", lambda m: str(row.get(m.group(1), "")).strip(), tpl)


def load_mapping(path) -> dict:
    p = Path(path)
    m = yaml.safe_load(p.read_text(encoding="utf-8"))
    for k in ("source", "label", "id"):
        if k not in m:
            raise ValueError(f"mapping needs `{k}`")
    if not _IDENT.match(m["label"]) or not all(
        _IDENT.match(v) for v in [m.get("rests_on", {}).get("rel", "RESTS_ON")] + [l["rel"] for l in m.get("links", [])]
    ):
        raise ValueError("label and relationship names must be plain identifiers")
    m["_dir"] = p.parent
    return m


def plan(conn, mapping: dict) -> dict:
    """Read the source and compute what applying would do. Writes nothing."""
    src = mapping["_dir"] / mapping["source"]
    nodes, edges, unmatched = {}, [], []
    cfg = mapping.get("rests_on")
    for row in _rows(src):
        nid = _fmt(mapping["id"], row)
        if not nid or nid in nodes:
            continue
        props = {}
        for prop, col in (mapping.get("props") or {}).items():
            v = row.get(col)
            if v not in (None, ""):
                props[prop] = v
        nodes[nid] = props
        if cfg:
            for cite in [c.strip() for c in str(row.get(cfg["column"], "")).split(cfg.get("sep", ";")) if c.strip()]:
                k = canon_key(cite)
                hit = conn.execute("MATCH (s:Statute {canon: $k}) RETURN s.id AS id", {"k": k}).fetchall() if k else []
                if hit:
                    edges.append(
                        (
                            nid,
                            cfg.get("rel", "RESTS_ON"),
                            hit[0].data()["id"] if hasattr(hit[0], "data") else hit[0]["id"],
                            "canonical-key",
                        )
                    )
                else:
                    unmatched.append(
                        {"node": nid, "citation": cite, "reason": "unrecognised form" if k is None else "not in graph"}
                    )
        for link in mapping.get("links", []):
            edges.append((nid, link["rel"], _fmt(link["to"], row), "mapping"))
    existing = (
        {
            r.data()["id"] if hasattr(r, "data") else r["id"]
            for r in conn.execute(f"MATCH (n:{mapping['label']}) RETURN n.id AS id").fetchall()
        }
        if _has_label(conn, mapping["label"])
        else set()
    )
    return {
        "source": str(src.name),
        "label": mapping["label"],
        "nodes": len(nodes),
        "new": len([n for n in nodes if n not in existing]),
        "matched_existing": len([n for n in nodes if n in existing]),
        "edges": len(edges),
        "unmatched_citations": unmatched,
        "_nodes": nodes,
        "_edges": edges,
    }


def _has_label(conn, label) -> bool:
    try:
        return bool(conn.execute(f"MATCH (n:{label}) RETURN n.id AS id LIMIT 1").fetchall())
    except Exception:
        return False


def apply(conn, mapping: dict) -> dict:
    p = plan(conn, mapping)
    label, prov = mapping["label"], f"import:{mapping['source']}"
    date_props = set(mapping.get("date_props", []))
    run_id = "run:import:" + dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%S%f")
    with_tx = getattr(conn, "autocommit", True) is False
    try:
        for nid, props in p["_nodes"].items():
            sets = ", ".join(
                f"n.{k} = coalesce(n.{k}, $p.{k})" for k in props if _IDENT.match(k) and k not in date_props
            )
            sets += (", " if sets else "") + "n.prov = coalesce(n.prov, $prov)"
            for k in date_props:
                src_k = k[:-2] if k.endswith("_d") else k
                if src_k in props:
                    sets += f", n.{k} = coalesce(n.{k}, date($p.{src_k}))"
            conn.execute(f"MERGE (n:{label} {{id: $id}}) SET {sets}", {"id": nid, "p": props, "prov": prov})
        for s, rel, d, how in p["_edges"]:
            conn.execute(
                f"MATCH (a {{id: $s}}), (b {{id: $d}}) MERGE (a)-[r:{rel}]->(b) SET r.prov = coalesce(r.prov, $prov), r.align = coalesce(r.align, $how)",
                {"s": s, "d": d, "prov": prov, "how": how},
            )
        if mapping.get("stale_from"):
            col = mapping["stale_from"]
            conn.execute(
                f"MATCH (a:{label})-[r:RESTS_ON {{prov: $prov}}]->(s)<-[:AMENDS]-(e:Event) WHERE a.{col} IS NOT NULL AND e.start_d > a.{col} "
                f"MERGE (e)-[x:OUTDATES]->(a) SET x.lag_days = duration.inDays(a.{col}, e.start_d).days, x.prov = $prov, "
                f"r.stale = true, r.stale_reason = s.text + ' amended on ' + toString(e.start_d) + ', after ' + toString(a.{col})",
                {"prov": prov},
            )
        if mapping.get("domain"):
            conn.execute(
                f"MATCH (a:{label}) WHERE a.prov = $prov SET a.domain = $d", {"prov": prov, "d": mapping["domain"]}
            )
        conn.execute(
            "CREATE (:Meta {id: $id, kind: 'import', source: $src, nodes: $n, edges: $e, unmatched: $u})",
            {
                "id": run_id,
                "src": mapping["source"],
                "n": p["nodes"],
                "e": p["edges"],
                "u": len(p["unmatched_citations"]),
            },
        )
        if with_tx:
            conn.commit()
    except Exception:
        if with_tx:
            conn.rollback()
        raise
    return {**{k: v for k, v in p.items() if not k.startswith("_")}, "applied": True, "run": run_id}
