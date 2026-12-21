"""Emit ontology/supergraph.json: the static layers of the supergraph as plain data.

Five layers, one node/edge shape. Nothing here is hand-written: every node is read from a file that already owns the fact.

  file      source and data files that matter to the explorer (path, bytes)
  function  top-level Python defs/classes (ast) and JS functions/modules (regex), each DEFINED_IN a file
  schema    ui-catalog components and their props, ontology kinds, relations, query fields
  logic     named queries from sources.json (params, fields, kinds read, relations read)
  doc       NOT here: the Builder document is live data, joined in the browser by explorer/supergraph.js

Edges: DEFINES, IMPORTS, TESTS, DECLARED_IN (logic/schema -> the file that states it), RENDERED_BY (component -> template),
READS (logic -> kind/relation), RETURNS (logic -> field), HAS_PROP (component -> prop).
Deterministic (sorted), no network, no model. Run: python3 tools/gen_supergraph.py [--check]
"""

from __future__ import annotations

import ast
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "ontology" / "supergraph.json"
SELF = "ontology/supergraph.json"
GLOBS = [
    "bench/*.py",
    "harness/src/sovharness/*.py",
    "src/sovctx/*.py",
    "explorer/*.js",
    "explorer/wasm_template.html",
    "tools/*.py",
    "tools/*.js",
    "tests/*.py",
    "ontology/*.json",
]
JS_FN = re.compile(r"^(?:async\s+)?function\s+([A-Za-z_$][\w$]*)|^const\s+([A-Z][A-Za-z0-9_]*)\s*=\s*\(\(\)\s*=>", re.M)


def build() -> dict:
    nodes: dict[str, dict] = {}
    edges: set[tuple[str, str, str]] = set()

    def node(i: str, layer: str, name: str, **kw):
        nodes.setdefault(i, {"id": i, "layer": layer, "name": name, **kw})

    files = sorted(
        {
            p
            for g in GLOBS
            for p in ROOT.glob(g)
            if p.is_file() and "__pycache__" not in p.parts and p.relative_to(ROOT).as_posix() != SELF
        }
    )
    texts = {}
    for p in files:
        rel = p.relative_to(ROOT).as_posix()
        t = p.read_text(errors="ignore")
        texts[rel] = t
        node("file:" + rel, "file", p.name, path=rel)
    mods = {
        r[len("src/") : -3].replace("/", "."): r for r in texts if r.startswith("src/sovctx/") and r.endswith(".py")
    }
    for rel, t in texts.items():
        fid = "file:" + rel
        if rel.endswith(".py"):
            try:
                tree = ast.parse(t)
            except SyntaxError:
                continue
            for n in tree.body:
                if rel.startswith("tests/"):
                    break  # test functions are reached through TESTS edges, not as nodes
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and not n.name.startswith("_"):
                    node(f"fn:{rel}:{n.name}", "function", n.name, path=rel, lang="py")
                    edges.add((fid, f"fn:{rel}:{n.name}", "DEFINES"))
            seen = set()
            for n in ast.walk(tree):
                if isinstance(n, ast.ImportFrom) and n.module:
                    seen.add(n.module)
                    seen.update(f"{n.module}.{a.name}" for a in n.names)
                elif isinstance(n, ast.Import):
                    seen.update(a.name for a in n.names)
            for m in seen:
                if m in mods and mods[m] != rel:
                    edges.add((fid, "file:" + mods[m], "TESTS" if rel.startswith("tests/") else "IMPORTS"))
        elif rel.endswith((".js", ".html")):
            for m in JS_FN.finditer(t):
                name = m.group(1) or m.group(2)
                node(f"fn:{rel}:{name}", "function", name, path=rel, lang="js")
                edges.add((fid, f"fn:{rel}:{name}", "DEFINES"))
    # schema: components and props
    cat = json.loads(texts["ontology/ui-catalog.json"])["components"]
    tpl = texts["explorer/wasm_template.html"]
    start = tpl.find("\nfunction uiRender(")
    ui_body = tpl[start : tpl.find("\nfunction ", start + 10)] if start >= 0 else ""
    for name, c in sorted(cat.items()):
        cid = "schema:component:" + name
        node(cid, "schema", name, sub="component")
        edges.add((cid, "file:ontology/ui-catalog.json", "DECLARED_IN"))
        if re.search(r"['\"]" + name + r"['\"]|\b" + name + r"\b", tpl):
            edges.add((cid, "file:explorer/wasm_template.html", "RENDERED_BY"))
        if re.search(r"['\"]" + name + r"['\"]", ui_body):
            edges.add((cid, "fn:explorer/wasm_template.html:uiRender", "RENDERED_BY"))
        for p, spec in sorted(c.get("props", {}).items()):
            pid = f"schema:prop:{name}.{p}"
            node(pid, "schema", p, sub="prop", type=spec.get("type"), required=bool(spec.get("required")))
            edges.add((cid, pid, "HAS_PROP"))
    # logic: named queries, their fields and the kinds they read
    src = json.loads(texts["ontology/sources.json"])["sources"]
    for s in src:
        qid = "logic:" + s["id"]
        node(qid, "logic", s["title"], sub="query", op=s["operationId"], params=s["params"], ready=s["ready"])
        edges.add((qid, "file:ontology/sources.json", "DECLARED_IN"))
        for k in s["kinds"]:
            node("schema:kind:" + k, "schema", k, sub="kind")
            edges.add((qid, "schema:kind:" + k, "READS"))
        for r in s["relations"]:
            node("schema:relation:" + r, "schema", r, sub="relation")
            edges.add((qid, "schema:relation:" + r, "READS"))
        for f in s["fields"]:
            fid = f"schema:field:{s['id']}.{f['name']}"
            node(fid, "schema", f["name"], sub="field", role=f.get("role"), unit=f.get("unit"), grain=f.get("grain"))
            edges.add((qid, fid, "RETURNS"))
    # domains: declared in ontology/domains.json; packs and kinds are attached by data, never by name matching in code
    dom = json.loads((ROOT / "ontology" / "domains.json").read_text())["domains"]
    node("file:ontology/domains.json", "file", "domains.json", path="ontology/domains.json")
    for d in dom:
        did = "domain:" + d["id"]
        node(did, "domain", d["name"], coverage=d["coverage"], caveat=d["caveat"])
        edges.add((did, "file:ontology/domains.json", "DECLARED_IN"))
        for k in d["kinds"]:
            node("schema:kind:" + k, "schema", k, sub="kind")
            edges.add(("schema:kind:" + k, did, "IN_DOMAIN"))
        for pk in sorted((ROOT / "packs").glob("*/nodes.jsonl")):
            name = pk.parent.name
            if not any(name.startswith(x) for x in d["packPrefixes"]):
                continue
            pid = "pack:" + name
            labels: dict[str, int] = {}
            for line in pk.read_text().splitlines():
                lb = json.loads(line).get("label") or json.loads(line).get("kind") or json.loads(line).get("type")
                labels[lb] = labels.get(lb, 0) + 1
            node(pid, "file", name, sub="pack", path="packs/" + name, nodes=sum(labels.values()))
            edges.add((pid, did, "IN_DOMAIN"))
            for lb in labels:
                node("schema:kind:" + lb, "schema", lb, sub="kind")
                edges.add((pid, "schema:kind:" + lb, "HAS_KIND"))
                if (
                    lb not in d["kinds"]
                ):  # a kind a domain's data carries belongs to it too, so shared kinds such as Event join several
                    edges.add(("schema:kind:" + lb, did, "IN_DOMAIN"))
    # agents: declared in ontology/agents.json; each one lives in a file and calls into others
    for a in json.loads(texts["ontology/agents.json"])["agents"]:
        aid = "agent:" + a["id"]
        node(aid, "agent", a["name"], role=a["role"], meter=a["meter"])
        edges.add((aid, "file:ontology/agents.json", "DECLARED_IN"))
        for f, rel_t in [(a["file"], "IMPLEMENTED_IN")] + [(u, "USES") for u in a["uses"]]:
            if "file:" + f not in nodes:
                raise SystemExit(f"ontology/agents.json: {a['id']} names {f}, which is not a file the supergraph reads")
            edges.add((aid, "file:" + f, rel_t))
    # a query id stated in another data file is declared there too
    for rel, t in texts.items():
        if rel.startswith("ontology/") and rel != "ontology/sources.json":
            for s in src:
                if s["id"] in t:
                    edges.add(("logic:" + s["id"], "file:" + rel, "DECLARED_IN"))
    return {
        "$schema": "sovctx-supergraph/0.1",
        "note": "Static layers of the supergraph, generated by tools/gen_supergraph.py. The doc layer is joined live in the browser.",
        "nodes": sorted(nodes.values(), key=lambda n: n["id"]),
        "edges": [{"s": a, "d": b, "t": t} for a, b, t in sorted(edges)],
    }


if __name__ == "__main__":
    out = json.dumps(build(), separators=(",", ":"), ensure_ascii=False) + "\n"
    if "--check" in sys.argv:
        # Functions come and go with every edit; the check covers the layers that are declared (files, schema, logic and their edges).
        def stable(g):
            fn = {n["id"] for n in g["nodes"] if n["layer"] == "function"}
            return (
                [n for n in g["nodes"] if n["layer"] != "function"],
                [e for e in g["edges"] if e["d"] not in fn and e["s"] not in fn],
            )

        have = json.loads(OUT.read_text()) if OUT.exists() else None
        sys.exit(
            0
            if have and stable(have) == stable(json.loads(out))
            else "ontology/supergraph.json is stale: run tools/gen_supergraph.py"
        )
    OUT.write_text(out)
    g = json.loads(out)
    print(len(g["nodes"]), "nodes", len(g["edges"]), "edges")
