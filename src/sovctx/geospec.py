"""OpenAPI -> tools -> graph. One spec (openapi/geo.yaml) is the source for MCP tool schemas, argument checks and the graph's catalogue of operations."""

from __future__ import annotations

from pathlib import Path

import yaml

SPEC = Path(__file__).resolve().parents[2] / "openapi" / "geo.yaml"


def load(path=SPEC) -> dict:
    return yaml.safe_load(Path(path).read_text())


def operations(spec: dict) -> dict:
    out = {}
    for path, item in spec["paths"].items():
        for op in item.values():
            out[op["operationId"]] = {"path": path, **op}
    return out


def mcp_tools(spec: dict) -> dict:
    """{sovctx_<op>: (description, properties, required)}, the shape mcp_server.TOOLS uses."""
    tools = {}
    for name, op in operations(spec).items():
        props, req = {}, []
        for p in op["parameters"]:
            s = p["schema"]
            props[p["name"]] = {"type": "integer" if s["type"] == "integer" else s["type"]}
            if s["type"] == "string" and "enum" in s:
                props[p["name"]]["enum"] = s["enum"]
            if p.get("required"):
                req.append(p["name"])
        tools[f"sovctx_{name}"] = (op["summary"], props, req)
    return tools


def check_args(spec: dict, op: str, args: dict) -> list[str]:
    """Violations of the spec's bounds/enums/required list; empty means the call is valid."""
    o = operations(spec)[op]
    errs, known = [], {p["name"] for p in o["parameters"]}
    errs += [f"unknown argument {k}" for k in args if k not in known]
    for p in o["parameters"]:
        s, v = p["schema"], args.get(p["name"])
        if v is None:
            if p.get("required"):
                errs.append(f"{p['name']} is required")
            continue
        if s["type"] in ("number", "integer"):
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                errs.append(f"{p['name']} must be a number")
                continue
            if "minimum" in s and v < s["minimum"]:
                errs.append(f"{p['name']} {v} below {s['minimum']}")
            if "maximum" in s and v > s["maximum"]:
                errs.append(f"{p['name']} {v} above {s['maximum']}")
            if "exclusiveMinimum" in s and v <= s["exclusiveMinimum"]:
                errs.append(f"{p['name']} must exceed {s['exclusiveMinimum']}")
        elif "enum" in s and v not in s["enum"]:
            errs.append(f"{p['name']} {v!r} not in {s['enum']}")
    return errs


def graph(spec: dict) -> tuple[list[dict], list[dict]]:
    """Operations and parameters as graph nodes so an agent can discover verbs with Cypher; Operation -READS-> ontology class."""
    nodes, edges = [], []
    lic = "project-internal"
    for name, op in operations(spec).items():
        oid = f"op:geo/{name}"
        nodes.append(
            {
                "id": oid,
                "label": "Operation",
                "text": op["summary"],
                "path": op["path"],
                "prov": "openapi/geo.yaml",
                "license": lic,
                "domain": "geo",
            }
        )
        edges.append(
            {"src": oid, "type": "READS", "dst": f"class:{op['x-reads']}", "prov": "x-reads in openapi/geo.yaml"}
        )
        for p in op["parameters"]:
            pid = f"{oid}/{p['name']}"
            nodes.append(
                {
                    "id": pid,
                    "label": "Parameter",
                    "text": p["name"],
                    "required": bool(p.get("required")),
                    "type": p["schema"]["type"],
                    "prov": "openapi/geo.yaml",
                    "license": lic,
                    "domain": "geo",
                }
            )
            edges.append({"src": oid, "type": "HAS_PARAM", "dst": pid, "prov": "openapi/geo.yaml"})
    return nodes, edges
