"""The generated data sources as one runnable set, shared by the HTTP server and the MCP server.

WHY: serve.py and mcp_server.py both need "run source X with these arguments", and both must refuse the same bad calls. The route and tool lists
come from ontology/openapi.json (the file a client is given), so neither surface can offer what the spec does not declare, and the two cannot drift.
"""

from __future__ import annotations

import json
from pathlib import Path

from . import queries as q

ROOT = Path(__file__).resolve().parents[2]
_SOURCES: dict | None = None


def spec() -> dict:
    return json.loads((ROOT / "ontology" / "openapi.json").read_text())


def sources() -> dict:
    """The generated data sources as {operationId: (cypher, params, limit)}. The route list and the parameter types come from
    ontology/openapi.json, the file a client is given, so the server cannot serve what the spec does not declare."""
    global _SOURCES
    if _SOURCES is None:
        cy = {b["id"]: b for b in json.loads((ROOT / "ontology" / "ui-bindings.json").read_text())["queries"]}
        by_op = {
            s["operationId"]: s["id"] for s in json.loads((ROOT / "ontology" / "sources.json").read_text())["sources"]
        }
        out = {}
        for item in spec()["paths"].values():
            op = item["get"]
            b = cy[by_op[op["operationId"]]]
            out[op["operationId"]] = (
                b["cypher"],
                {p["name"]: p["schema"]["type"] for p in op["parameters"]},
                b["limit"],
            )
        _SOURCES = out
    return _SOURCES


def run_source(conn, op, a):
    """Run one declared source with its declared parameters. Missing, unknown or mistyped parameters are refused before anything runs."""
    cypher, types, limit = sources()[op]
    extra = sorted(set(a) - set(types))
    if extra:
        raise q.QueryError(f"unknown parameter {extra[0]}", "declared: " + (", ".join(types) or "none"))
    params = {}
    for name, kind in types.items():
        if name not in a:
            raise q.QueryError(f"missing parameter {name}", f"{op} needs {', '.join(types)}")
        v = a[name]
        if kind == "integer":
            if isinstance(v, bool) or not isinstance(v, (int, str)):
                raise q.QueryError(f"{name} must be a whole number", "pass digits only")
            try:
                v = int(v)
            except ValueError:
                raise q.QueryError(f"{name} must be a whole number", "pass digits only") from None
        elif not isinstance(v, str):
            raise q.QueryError(f"{name} must be text", "pass a string")
        params[name] = v
    return q.run(conn, cypher, params, limit)["rows"]


def run_geo(conn, op, a):
    """Run one geo verb from query-string text: each value is read as its declared type, checked against the spec's bounds, then run.
    openapi/geo.yaml is the only description of the verbs, so the HTTP route cannot accept what the MCP tool and the CLI would refuse."""
    from . import geo, geospec

    gs = geospec.load()
    o = geospec.operations(gs)[op]
    typed = {}
    for p in o["parameters"]:
        if p["name"] not in a:
            continue
        v, kind = a[p["name"]], p["schema"]["type"]
        if kind in ("number", "integer"):
            try:
                v = float(v) if kind == "number" else int(v)
            except (TypeError, ValueError):
                raise q.QueryError(f"{p['name']} must be a number", "pass digits, a sign and a point only") from None
        typed[p["name"]] = v
    errs = geospec.check_args(gs, op, {**typed, **{k: v for k, v in a.items() if k not in typed}})
    if errs:
        raise q.QueryError("; ".join(errs), "see openapi/geo.yaml for the bounds")
    fn, required, optional = geo.VERBS[op]
    return fn(conn, **{k: typed[k] for k in required + optional if k in typed})


def geo_ops() -> set:
    from . import geo

    return set(geo.VERBS)


def mcp_tools() -> dict:
    """{sovctx_<operationId>: (description, properties, required)}, the shape mcp_server.TOOLS uses, read from the spec.
    The description adds the row's column names so an agent knows what comes back before it calls."""
    from . import geospec

    s = spec()
    out = {}
    for name, (desc, props, req) in geospec.mcp_tools(s).items():
        op = name.removeprefix("sovctx_")
        ref = next(i["get"] for i in s["paths"].values() if i["get"]["operationId"] == op)["responses"]["200"][
            "content"
        ]["application/json"]["schema"]["items"]["$ref"]
        cols = list(s["components"]["schemas"][ref.rsplit("/", 1)[1]]["properties"])
        out[name] = (f"{desc}. Read-only. Rows have: {', '.join(cols)}.", props, req)
    return out


MCP_TOOLS = mcp_tools()


def lookup(conn, name, a):
    """A callable for a source tool, or None when `name` is not one."""
    op = name.removeprefix("sovctx_")
    if name in MCP_TOOLS and op in sources():
        return lambda: {"source": op, "rows": (rows := run_source(conn, op, a)), "count": len(rows)}
    return None
