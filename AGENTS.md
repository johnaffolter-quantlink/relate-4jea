# Agent guide

sovctx finds court decisions, tax rules and orders that rest on something that has since changed, and shows the proof. One Relate file holds the graph: `store/sovctx.rl`.

## Run
```bash
pip install -e .
sovctx --mode table --limit 10 agenda --domain law   # what to review first
sovctx why opinion:cap:9488519                       # rule, path through the graph, strength
```

## MCP (stdio, read-only by default)
`python3 -m sovctx.mcp_server` with `PYTHONPATH=src` (see `mcp.json`). Call order: `sovctx_schema`, then `sovctx_agenda`, `sovctx_why`, `sovctx_dependents`, `sovctx_timeline`. Write tools (`sovctx_review`, `sovctx_claim`, `sovctx_remember`) are marked as non-read-only. `SOVCTX_TOOLS=all` lists every tool.

The Agents screen never writes. Its four writes are `sovctx control pause|resume <agent>` (ontology/agent-budgets.json) and `sovctx control approve|decline <run> --by NAME` (one line in improve/schedule-runs.jsonl); run them yourself. Resume needs `--usd` and never raises the shared cap.

## Rules
- A flag means "a source this rests on changed after it". It does not mean the decision is wrong. Quote the strength and basis when you report one.
- Prefer a tool over raw Cypher. For Cypher, use `sovctx cypher "<query>"` (read-only unless `--write`).
- Cypher style: uppercase keywords, one clause per line, UPPER_SNAKE relationship types, parameters instead of string building.
- Do not edit `store/sovctx.rl` by hand. Rebuild with `sovctx build`.

More: `skill/SKILL.md` (commands), `docs/EXTEND.md` (add your own data), `ontology/schema.cypher` (data model).
