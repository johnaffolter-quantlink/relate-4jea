"""Write ontology/sources.json and ontology/openapi.json: what each data source is, before anything binds to it.

python3 tools/gen_sources.py          write
python3 tools/gen_sources.py --check  fail if either file is stale (CI)

WHY: the Builder lets a person bind a block to a query. Before it does, the source has to say what it returns, what the
ontology knows about it and what running it costs. Each source goes through five hops, and a hop that cannot be answered
comes back "unresolved" with the reason; nothing is guessed from a column name.

  kinds     every node label and relationship type the query reads is declared in the ontology (sovctx.ogs.yaml)
  params    every $parameter is declared, and the query is read-only
  fields    every returned column comes from a declared property or a stated aggregate, with a type seen on real rows
  grain     a dimension column names the grain it groups by (year, identifier, label); a measure needs none
  unit      a measure has a unit the expression states (count). Anything else has no registered unit
  workload  the query ends in a LIMIT, and the rows and milliseconds seen on the real store are recorded

openapi.json describes the same sources as read-only operations (OpenAPI 3.1), so any client that speaks it can see them.
"""

import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src")]

BINDINGS = ROOT / "ontology" / "ui-bindings.json"
OGS = ROOT / "ontology" / "sovctx.ogs.yaml"
OUT_SOURCES = ROOT / "ontology" / "sources.json"
OUT_OPENAPI = ROOT / "ontology" / "openapi.json"
SAMPLE = {"id": "statute:C.R.S. § 5-12-102", "y": "2000", "yi": 2000}
WRITE = re.compile(r"\b(CREATE|MERGE|DELETE|DETACH|SET|REMOVE|DROP|LOAD)\b", re.I)


def read_ontology() -> tuple[dict[str, dict[str, str]], set[str]]:
    """Node labels with their property types, and relationship types, from the declared schema (no YAML dependency)."""
    text = OGS.read_text()
    nodes: dict[str, dict[str, str]] = {}
    rels: set[str] = set()
    section = label = None
    for line in text.splitlines():
        if re.match(r"^(nodes|relationships):", line):
            section = line.split(":")[0]
            continue
        if section == "nodes":
            m = re.match(r"^  (\w+):\s*$", line)
            if m:
                label = m.group(1)
                nodes[label] = {}
                continue
            m = re.match(r"^      (\w+): \{type: (\w+)", line)
            if m and label:
                nodes[label][m.group(1)] = m.group(2)
        elif section == "relationships":
            m = re.match(r"^  (\w+):\s*$", line)
            if m:
                rels.add(m.group(1))
    # the header says these join several label pairs and so are not declared per pair
    for m in re.finditer(r"declared here: ([A-Z_, ]+)\.", text):
        rels.update(x.strip() for x in m.group(1).split(","))
    return nodes, rels


def split_return(cypher: str) -> list[tuple[str, str]]:
    """(expression, alias) for each returned column, splitting on top-level commas only."""
    tail = re.split(r"\bRETURN\b", cypher, maxsplit=1, flags=re.I)[-1]
    tail = re.split(r"\b(ORDER BY|LIMIT)\b", tail, maxsplit=1, flags=re.I)[0]
    parts, depth, cur = [], 0, ""
    for ch in tail:
        depth += ch in "([{"
        depth -= ch in ")]}"
        if ch == "," and depth == 0:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    parts.append(cur)
    out = []
    for p in parts:
        m = re.match(r"^\s*(.*?)\s+AS\s+(\w+)\s*$", p, re.S | re.I)
        if m:
            out.append((" ".join(m.group(1).split()), m.group(2)))
    return out


def var_labels(cypher: str) -> dict[str, str]:
    return {m.group(1): m.group(2) for m in re.finditer(r"\((\w+):(\w+)", cypher)}


def classify(expr: str, vars_: dict[str, str], nodes: dict[str, dict[str, str]]) -> dict:
    """Role, grain, unit and declared origin of one returned column, from its expression alone."""
    agg = re.match(r"^(count|sum|min|max|avg)\(", expr, re.I)
    if agg:
        counted = agg.group(1).lower() in ("count", "sum")
        return {
            "role": "measure",
            "origin": "aggregate " + agg.group(1).lower(),
            "unit": "count" if counted else None,
            "grain": None,
        }
    yr = re.match(r"^substring\((\w+)\.(\w+),\s*0,\s*4\)$", expr)
    prop = re.match(r"^(\w+)\.(\w+)$", expr)
    ref = yr or prop
    if ref:
        v, p = ref.group(1), ref.group(2)
        label = vars_.get(v)
        declared = bool(label and p in nodes.get(label, {}))
        base = {"origin": f"{label}.{p}" if declared else None, "declared": declared}
        if yr:
            return {**base, "role": "dimension", "grain": "year", "unit": None}
        if p == "id":
            return {**base, "role": "dimension", "grain": "identifier", "unit": None}
        if declared and nodes[label][p] in ("FLOAT", "INTEGER"):
            return {**base, "role": "measure", "grain": None, "unit": None}
        return {**base, "role": "dimension", "grain": "label", "unit": None}
    return {"role": "unknown", "origin": None, "grain": None, "unit": None}


def run_query(cypher: str, params: dict):
    from sovctx import queries as q
    from sovctx.db import open_store

    store = ROOT / "store" / "sovctx.rl"
    with open_store(store, read_only=True) as c:
        t = time.perf_counter()
        r = q.run(c, cypher, params, limit=5000)
        return r, round((time.perf_counter() - t) * 1000)


def jtype(v) -> str:
    return (
        "integer"
        if isinstance(v, bool) is False and isinstance(v, int)
        else "number"
        if isinstance(v, float)
        else "boolean"
        if isinstance(v, bool)
        else "string"
    )


def describe(q: dict, nodes: dict, rels: set[str], observed: dict | None) -> dict:
    cy = q["cypher"]
    vars_ = var_labels(cy)
    labels = sorted(set(re.findall(r"\(\w*:(\w+)", cy)))
    types = sorted(set(re.findall(r"\[\w*:(\w+)", cy)))
    cols = []
    for expr, alias in split_return(cy):
        if re.fullmatch(r"\w+", expr):  # a name carried through WITH: classify what it was defined as
            w = re.search(r"([^,]+?)\s+AS\s+" + expr + r"\b", " ".join(cy.split("RETURN")[0].split("WITH")[1:]))
            if w:
                expr = " ".join(w.group(1).split())
        c = classify(expr, vars_, nodes)
        row = {"name": alias, "expression": expr, **c}
        if observed and observed["rows"]:
            row["type"] = jtype(observed["rows"][0].get(alias))
        cols.append(row)
    hops = {}
    missing = [x for x in labels if x not in nodes] + [x for x in types if x not in rels]
    hops["kinds"] = {
        "ok": not missing and bool(labels),
        "why": "undeclared in the ontology: " + ", ".join(missing)
        if missing
        else ("reads no node labels" if not labels else ""),
    }
    used = set(re.findall(r"\$(\w+)", cy))
    declared = set(q.get("params", []))
    hops["params"] = {
        "ok": used == declared and not WRITE.search(cy),
        "why": ""
        if used == declared and not WRITE.search(cy)
        else "parameters differ from the declared list, or the query writes",
    }
    bad = [
        c["name"]
        for c in cols
        if c["role"] == "unknown" or (c["role"] != "measure" or c.get("origin")) and c.get("declared") is False
    ]
    hops["fields"] = {
        "ok": bool(cols) and not bad and (observed is not None),
        "why": ""
        if cols and not bad and observed is not None
        else (
            "columns not traceable to a declared property or aggregate: " + ", ".join(bad)
            if bad
            else "not run on a real store"
        ),
    }
    dims = [c for c in cols if c["role"] == "dimension"]
    hops["grain"] = {
        "ok": all(c["grain"] for c in dims),
        "why": "" if all(c["grain"] for c in dims) else "a dimension has no stated grain",
    }
    meas = [c for c in cols if c["role"] == "measure"]
    nounit = [c["name"] for c in meas if not c["unit"]]
    hops["unit"] = {"ok": not nounit, "why": "" if not nounit else "no unit registered for " + ", ".join(nounit)}
    bounded = bool(re.search(r"\bLIMIT\s+\d+\s*$", cy))
    hops["workload"] = {
        "ok": bounded and observed is not None,
        "why": "" if bounded and observed is not None else "unbounded or not measured",
    }
    pipeline = [
        {"step": "read", "what": "Run the parameterized query on the local graph", "reads": labels + types},
        {
            "step": "shape",
            "what": "Pick the columns a block shows (value, chart, table)",
            "columns": [c["name"] for c in cols],
        },
        {"step": "bind", "what": "Hand the shaped rows to a block; page state refreshes it"},
    ]
    return {
        "id": q["id"],
        "title": q["title"],
        "operationId": q["id"].replace("q:", "get_"),
        "params": q.get("params", []),
        "fields": cols,
        "kinds": labels,
        "relations": types,
        "hops": hops,
        "ready": all(h["ok"] for h in hops.values()),
        "pipeline": pipeline,
        "workload": {
            "read_only": not WRITE.search(cy),
            "limit": q.get("limit"),
            "rows": len(observed["rows"]) if observed else None,
            "ms": observed["ms"] if observed else None,
        },
    }


def row_name(operation_id: str) -> str:
    """get_states_flagged -> StatesFlaggedRow: the type a generated client gives one returned row."""
    return "".join(w.capitalize() for w in operation_id.removeprefix("get_").split("_")) + "Row"


def openapi(sources: list[dict]) -> dict:
    paths, schemas = {}, {}
    for s in sources:
        props = {}
        for f in s["fields"]:
            props[f["name"]] = {
                "type": f.get("type", "string"),
                "x-role": f["role"],
                **({"x-grain": f["grain"]} if f["grain"] else {}),
                **({"x-unit": f["unit"]} if f["unit"] else {}),
            }
        name = row_name(s["operationId"])
        assert name not in schemas, name
        schemas[name] = {"type": "object", "description": s["title"], "required": list(props), "properties": props}
        paths["/" + s["operationId"]] = {
            "get": {
                "operationId": s["operationId"],
                "summary": s["title"],
                "parameters": [
                    {
                        "name": p,
                        "in": "query",
                        "required": True,
                        "schema": {"type": "integer" if isinstance(SAMPLE.get(p), int) else "string"},
                    }
                    for p in s["params"]
                ],
                "responses": {
                    "200": {
                        "description": "Rows",
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "array",
                                    "maxItems": s["workload"]["limit"],
                                    "items": {"$ref": "#/components/schemas/" + name},
                                }
                            }
                        },
                    },
                    "400": {"$ref": "#/components/responses/Error"},
                },
                "x-sovctx": {
                    "kinds": s["kinds"],
                    "relations": s["relations"],
                    "hops": {k: v["ok"] for k, v in s["hops"].items()},
                    "ready": s["ready"],
                    "readOnly": s["workload"]["read_only"],
                },
            }
        }
    schemas["Error"] = {
        "type": "object",
        "required": ["error"],
        "properties": {"error": {"type": "string"}, "hint": {"type": "string"}},
    }
    return {
        "openapi": "3.1.0",
        "info": {
            "title": "sovctx local graph sources",
            "version": "1",
            "description": "Read-only, bounded queries on the local graph. Generated by tools/gen_sources.py.",
        },
        "servers": [
            {"url": "http://127.0.0.1:8765/api", "description": "python3 -m sovctx.serve; binds 127.0.0.1 only"}
        ],
        "paths": paths,
        "components": {
            "schemas": schemas,
            "responses": {
                "Error": {
                    "description": "A refused or failed call",
                    "content": {"application/json": {"schema": {"$ref": "#/components/schemas/Error"}}},
                }
            },
        },
    }


def build() -> tuple[str, str]:
    nodes, rels = read_ontology()
    out = []
    for q in json.loads(BINDINGS.read_text())["queries"]:
        observed = None
        try:
            r, ms = run_query(q["cypher"], {p: SAMPLE[p] for p in q.get("params", [])})
            observed = {"rows": r["rows"], "ms": ms}
        except Exception:
            observed = None
        out.append(describe(q, nodes, rels, observed))
    for s in out:  # milliseconds vary run to run: keep the order of magnitude so the file is stable
        w = s["workload"]
        if w["ms"] is not None:
            w["ms"] = "<50" if w["ms"] < 50 else "<500" if w["ms"] < 500 else ">=500"
    doc = {
        "$schema": "sovctx-sources/0.1",
        "note": "Generated by tools/gen_sources.py. A hop that cannot be answered says why.",
        "sources": out,
    }
    return json.dumps(doc, indent=1, ensure_ascii=False) + "\n", json.dumps(
        openapi(out), indent=1, ensure_ascii=False
    ) + "\n"


def main() -> int:
    src, api = build()
    if "--check" in sys.argv:
        ok = (
            OUT_SOURCES.exists()
            and OUT_SOURCES.read_text() == src
            and OUT_OPENAPI.exists()
            and OUT_OPENAPI.read_text() == api
        )
        print(
            "sources.json and openapi.json are current" if ok else "sources are stale: run python3 tools/gen_sources.py"
        )
        return 0 if ok else 1
    OUT_SOURCES.write_text(src)
    OUT_OPENAPI.write_text(api)
    d = json.loads(src)["sources"]
    print(f"wrote {len(d)} sources, {sum(s['ready'] for s in d)} ready")
    for s in d:
        print(
            " ",
            s["id"],
            "ready" if s["ready"] else "; ".join(f"{k}: {v['why']}" for k, v in s["hops"].items() if not v["ok"]),
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
