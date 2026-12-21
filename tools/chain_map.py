"""Print what each link of the data-shape chain holds today, counted from the files, so the map is reproducible.

    python3 tools/chain_map.py

Chain: OpenAPI -> logic -> document -> spec -> SDK. Read-only; changes nothing.
"""

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src")]


def main() -> None:
    from sovctx import geospec, mcp_server
    from sovctx import serve as serve_mod

    geo = geospec.load()
    gen = json.loads((ROOT / "ontology" / "openapi.json").read_text())
    ops = lambda s: {o["operationId"] for p in s["paths"].values() for o in p.values()}  # noqa: E731
    mcp = set(mcp_server.TOOLS)
    contract = set(json.loads((ROOT / "docs" / "contracts" / "mcp-tools.json").read_text()))
    serve = (ROOT / "src" / "sovctx" / "serve.py").read_text()
    http = {}
    for verb in ("GET", "POST"):
        m = re.search(verb + r"\s*=\s*\{(.*?)\n\}", serve, re.S)
        http[verb] = re.findall(r'^\s*"([a-z_/]+)"\s*:', m.group(1), re.M) if m else []
    src = json.loads((ROOT / "ontology" / "sources.json").read_text())["sources"]
    sg = json.loads((ROOT / "ontology" / "supergraph.json").read_text())
    logic = [n["id"] for n in sg["nodes"] if n["layer"] == "logic"]
    page_schema = json.loads((ROOT / "spec" / "ui" / "page-slots.schema.json").read_text())
    resp = {c for s in (geo, gen) for p in s["paths"].values() for o in p.values() for c in o.get("responses", {})}

    print("OpenAPI 3.1 specs")
    print(
        f"  openapi/geo.yaml          {len(ops(geo))} ops (hand written; drives MCP tools, CLI args, graph catalogue); components: {list(geo.get('components', {}))}"
    )
    print(
        f"  ontology/openapi.json     {len(ops(gen))} ops (generated from ui-bindings.json); components: {list(gen.get('components', {}))}; servers: {gen.get('servers')}"
    )
    print(f"  response codes declared   {sorted(resp)}")
    print("Callable surfaces")
    print(f"  MCP tools                 {len(mcp)} (contract file lists {len(contract)}; same set: {mcp == contract})")
    served = set(serve_mod.sources())
    print(
        f"  HTTP routes (serve.py)    {len(http['GET'])} GET + {len(http['POST'])} POST without OpenAPI, plus {len(served)} generated sources and {len(serve_mod.geo_ops())} geo verbs, all in openapi/sovctx.openapi.json"
    )
    geo_tools = set(geospec.mcp_tools(geo))
    gen_tools = {f"sovctx_{o}" for o in ops(gen)}
    print(
        f"  with an OpenAPI source    {len((geo_tools | gen_tools) & mcp)} of {len(mcp)} MCP tools ({len(geo_tools & mcp)} geo, {len(gen_tools & mcp)} generated sources)"
    )
    print("Logic")
    print(
        f"  data sources              {len(src)} ({len(logic)} logic nodes in the supergraph); in generated OpenAPI: {len(src) == len(ops(gen))}"
    )
    print(
        f"  sources not served        {sorted(ops(gen) - served) or 'none: all served at /api/<operationId>'}; as MCP tools: {len(gen_tools & mcp)}"
    )
    print("Document")
    doc_schema = json.loads((ROOT / "spec" / "ui" / "builder-doc.schema.json").read_text())
    print(
        f"  Builder doc               {{v:1, goal, pages[{{id, blocks[]}}]}}; JSON Schema {doc_schema['$id']} ({len(doc_schema['$defs']['block']['properties']['type']['enum'])} block types), parseDoc stays hand-written"
    )
    print(
        f"  page-slots schema         {page_schema['$schema'].rsplit('/', 2)[-2]} $id {page_schema['$id']} (a different document)"
    )
    print("Spec")
    print(
        f"  openspec changes          {len(list((ROOT / 'openspec' / 'changes').iterdir()))}; SHACL shapes {[p.name for p in (ROOT / 'spec' / 'shapes').glob('*.ttl')]}"
    )
    print("SDK")
    merged = json.loads((ROOT / "openapi" / "sovctx.openapi.json").read_text())
    print(
        f"  merged spec               openapi/sovctx.openapi.json: {len(ops(merged))} ops (geo + sources), {len(merged['components']['schemas'])} named schemas"
    )
    clients = sorted(str(p.relative_to(ROOT)) for p in (ROOT / "sdk").glob("*/*") if p.suffix in (".py", ".ts"))
    print(
        f"  generated clients         {len(clients)}: {', '.join(clients) or 'none'}; examples/ai-sdk consumes the MCP server"
    )


if __name__ == "__main__":
    main()
