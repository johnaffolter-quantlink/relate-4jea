# The data-shape chain: OpenAPI, logic, document, spec, SDK

`python3 tools/chain_map.py` prints every number below from the files, so this map can be re-checked.

| Link | What exists | What is missing |
|---|---|---|
| OpenAPI | `openapi/geo.yaml` (3 operations, hand written) and `ontology/openapi.json` (12 operations, generated from `ui-bindings.json`). Both validate as OpenAPI 3.1. The generated one now has a named row schema per source, a shared `Error` response (`400`) and a `servers` entry. | The two specs are separate. `geo.yaml` still has no named row schemas or `servers`. |
| Callable surfaces | 74 MCP tools (`docs/contracts/mcp-tools.json`, checked by `tests/test_contracts.py`) and 16 HTTP routes in `serve.py`. | 15 of the 74 tools come from an OpenAPI spec: the 3 geo tools and the 12 generated sources (listed with `SOVCTX_TOOLS=all`, read-only). The other 59 tools and all 16 HTTP routes have none. |
| Logic | 12 data sources (`ontology/sources.json`), each passing five checks (kinds, params, fields, grain, unit, workload). They match the 12 `logic:q:*` supergraph nodes and the 12 operations, by `operationId`. | Served over HTTP at `/api/<operationId>` from the spec (parameter types and route list both come from `ontology/openapi.json`; `tests/test_serve_sources.py` checks every response against its schema and against the query run directly). Also 12 MCP tools (`tests/test_mcp_sources.py` checks each against the route's rows and schema). |
| Document | The Builder document `{v:1, goal, pages[{id, blocks[]}]}`. Blocks bind to a source by id, and the supergraph rebuilds its doc layer from it. | `spec/ui/builder-doc.schema.json` (JSON Schema 2020-12, `$id` `urn:sovctx:schema:builder-doc:1`), generated from `BuilderCore` by `tools/gen_doc_schema.py`, so a new block type changes it and a stale file fails. `parseDoc` stays hand-written and more forgiving (it drops unknown types and clamps geometry so old exports open). `page-slots.schema.json` is a different document. | The schema is not run in the browser. Grid fit (x + w <= 12), link targets and state names stay in `BuilderCore.validate`. |
| Spec | 10 OpenSpec changes (prose), two SHACL shape files, and the generated MCP contract. | Nothing states the Builder document or the sources as a spec that a test checks. |
| SDK | Nothing generated. `examples/ai-sdk` is a consumer of the MCP server. | A typed client for any of the surfaces. |

## Where the chain breaks, in the order a client would hit it

1. **One operation, three descriptions.** An operation can be an MCP tool, an HTTP route and an OpenAPI path, and only geo is derived from one source. The rest can drift apart; the contract test covers MCP only.
2. **The 12 sources are now reachable over HTTP and through MCP.** One tool per source, `sovctx_<operationId>`, built from `ontology/openapi.json`; HTTP and MCP run the same `sovctx.sources.run_source`, so they refuse the same bad calls.
3. **Named types (fixed for the 12 sources, not for geo).** Each source now has a `<Name>Row` schema, so a generated client can name a row. `geo.yaml` still returns inline shapes.
4. **The document schema (fixed).** The shape a person edits and exports is now a file a client can read, checked against what the Builder writes and against `parseDoc`.
5. **No generated SDK**, so nothing proves the specs are usable by a client.

## Proposed order (none built)

1. Done for the generated spec: a row schema per source, a shared error response and `servers: 127.0.0.1:8765`, validated in `tests/test_sources.py`. Still to do: the same for `geo.yaml`.
2. Done: `serve.py` serves the 12 sources from the spec that describes them, so the route list and parameter types come from the file. Done: the same for MCP (`src/sovctx/sources.py`, `tests/test_mcp_sources.py`).
3. Done: `spec/ui/builder-doc.schema.json`, with `tests/test_doc_schema.py` checking the starters, malformed documents and `parseDoc` both ways.
4. Merge the two OpenAPI files into one generated document, with the 74 MCP tools as the next step after that.
5. Generate one typed client from it with a local generator, and run it against `serve.py` in a test.
