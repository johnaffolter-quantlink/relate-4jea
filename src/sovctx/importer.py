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
                        {"node": nid, "citation": cite, "reason": "unrecognized form" if k is None else "not in graph"}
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
                f"MATCH (a {{id: $s}}) MATCH (b {{id: $d}}) MERGE (a)-[r:{rel}]->(b) SET r.prov = coalesce(r.prov, $prov), r.align = coalesce(r.align, $how)",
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


def load_pack(conn, pack_dir, apply=False, domain=None, stale_where=None):
    """Load a verified data pack (nodes.jsonl + edges.jsonl) by MERGE on id. Dry run unless apply=True.

    `stale_where` is an optional Cypher predicate over `r` (edge) and `b` (target) that marks matching RESTS_ON edges stale,
    for example "b.retracted = true AND r.cited_before_retraction = true".
    """
    d = Path(pack_dir)
    nodes = [json.loads(x) for x in (d / "nodes.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    edges = [json.loads(x) for x in (d / "edges.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    for n in nodes:
        if not _IDENT.match(n["label"]):
            raise ValueError(f"bad label {n['label']!r}")
    for e in edges:
        if not _IDENT.match(e["type"]):
            raise ValueError(f"bad relationship type {e['type']!r}")
    out = {"pack": d.name, "nodes": len(nodes), "edges": len(edges), "applied": False}
    if not apply:
        return out | {"hint": "add --apply to write (use a fork or a copy first)"}
    labels = {}
    for r in conn.execute("MATCH (n) WHERE n.id IS NOT NULL RETURN n.id AS id, labels(n)[0] AS l").fetchall():
        row = r.data() if hasattr(r, "data") else r
        labels[row["id"]] = row["l"]
    date_re = re.compile(r"\d{4}-\d{2}-\d{2}")
    by_label: dict = {}
    for n in nodes:
        labels[n["id"]] = n["label"]
        props = {
            k: v for k, v in n.items() if k not in ("id", "label") and v is not None and not isinstance(v, (dict, list))
        }
        if domain:
            props["domain"] = domain
        by_label.setdefault(n["label"], []).append({"id": n["id"], "p": props})
    for label, rows in by_label.items():
        conn.execute(f"CREATE INDEX IF NOT EXISTS FOR (n:{label}) ON (n.id)")
        for i in range(0, len(rows), 500):
            conn.execute(f"UNWIND $rows AS r MERGE (x:{label} {{id: r.id}}) SET x += r.p", {"rows": rows[i : i + 500]})
        for k in {k for r in rows for k, v in r["p"].items() if k.endswith("_d") and date_re.fullmatch(str(v))}:
            drows = [{"id": r["id"], "v": r["p"][k]} for r in rows if date_re.fullmatch(str(r["p"].get(k, "")))]
            for i in range(0, len(drows), 500):
                conn.execute(
                    f"UNWIND $rows AS r MATCH (x:{label} {{id: r.id}}) SET x.{k} = date(r.v)",
                    {"rows": drows[i : i + 500]},
                )
    groups: dict = {}
    skipped = 0
    for e in edges:
        sl, dl = labels.get(e["src"]), labels.get(e["dst"])
        if not sl or not dl:
            skipped += 1
            continue
        props = {
            k: v
            for k, v in e.items()
            if k not in ("src", "dst", "type") and v is not None and not isinstance(v, (dict, list))
        }
        groups.setdefault((sl, e["type"], dl), []).append({"s": e["src"], "d": e["dst"], "p": props})
    for (sl, t, dl), rows in groups.items():
        for i in range(0, len(rows), 500):
            conn.execute(
                f"UNWIND $rows AS r MATCH (a:{sl} {{id: r.s}}) MATCH (b:{dl} {{id: r.d}}) MERGE (a)-[x:{t}]->(b) SET x += r.p",
                {"rows": rows[i : i + 500]},
            )
    out["edges_skipped_missing_endpoint"] = skipped
    if stale_where:
        conn.execute(
            "MATCH (a)-[r:RESTS_ON]->(b) WHERE " + stale_where + " SET r.stale = true, "
            "r.stale_reason = coalesce(b.title, b.id) + ' was retracted on ' + toString(b.retraction_date)"
        )
    return out | {"applied": True}
