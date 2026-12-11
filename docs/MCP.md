# Agents over MCP

An agent (Claude Code, Cursor, any MCP host) gets the same answers a person gets from `sovctx agenda` and `sovctx why`, as
tools. The server is `src/sovctx/mcp_server.py`, started as `sovctx-mcp` after `make setup` (or
`PYTHONPATH=src python3 -m sovctx.mcp_server`).

## Register it
- **From the repo root:** `mcp.json` is already there and lists one server, `sovctx`. It needs nothing beyond `make setup`.
- **From anywhere else:** copy `mcp.example.json` and replace `/ABS/PATH/TO/REPO` with the clone's path.
- **Relate's own MCP server (optional):** needs the Relate CLI 1.6.0
  (`curl -sSfL https://relatedb.ai/install.sh | bash`). `mcp.example.json` includes it as a second entry, `relate`
  (`relate serve --mcp stdio --read-only --safe`, tool `read_cypher`). Delete that entry if you do not have the CLI; the
  `sovctx` server does not depend on it. Which one to use when: [SERVE.md](SERVE.md).

## Tools
12 core tools by default (`SOVCTX_TOOLS=all` lists 50): `sovctx_schema`, `sovctx_agenda`, `sovctx_why`, `sovctx_at_risk`,
`sovctx_dependents`, `sovctx_timeline`, `sovctx_as_of`, `sovctx_resolve`, `sovctx_forecast`, `sovctx_review`,
`sovctx_claim`, `sovctx_plan`. Call `sovctx_schema` first. The research-agent version of the lawyer's job is
`sovctx_agenda` (what to re-read first), then `sovctx_why` (the proof for one decision).

Writes (`sovctx_review`, `sovctx_claim`, `sovctx_remember`) are marked `readOnlyHint: false` and go to a private fork in
`store/work/`, never the committed store. Several agents coordinate through leases stored in the graph
(`src/sovctx/coord.py`); the measured effect is in [MEASURED.md](MEASURED.md) and the commands in
[REFERENCE.md](REFERENCE.md#multi-agent-and-multi-session-development-leases-forks).

## Agent working memory (optional)
`harness/` adds `sovctx_ask` (intent, plan, verified answer), code mode, saved queries, and findings published under leases.
Run `make demo-agents`; details in [`harness/README.md`](../harness/README.md). Code mode's measured effect with scripted agents, no model (73 to 14 calls,
115,942 to 32,992 input tokens over 7 tasks), is in [MEASURED.md](MEASURED.md).

## Check it
```bash
printf '%s\n' '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}' '{"jsonrpc":"2.0","id":2,"method":"tools/list"}' | sovctx-mcp
```
