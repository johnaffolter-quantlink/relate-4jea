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
12 core tools by default (`SOVCTX_TOOLS=all` lists 65, every entry in `sovctx.mcp_server.TOOLS`; the contract is
[contracts/mcp-tools.json](contracts/mcp-tools.json)): `sovctx_schema`, `sovctx_agenda`, `sovctx_why`, `sovctx_at_risk`,
`sovctx_dependents`, `sovctx_timeline`, `sovctx_as_of`, `sovctx_resolve`, `sovctx_forecast`, `sovctx_review`,
`sovctx_claim`, `sovctx_plan`. Call `sovctx_schema` first. The research-agent version of the lawyer's job is
`sovctx_agenda` (what to re-read first), then `sovctx_why` (the proof for one decision). `sovctx_timeline` takes a statute
id or citation and returns every amendment on file, each row marked when it repeals the section; an agent's own call history is `sovctx_steps`
(and `sovctx_call_audit` for who wrote a node; `sovctx_audit` is the fact consistency check).

**Extra tool: `sovctx_check`** (listed with `SOVCTX_TOOLS=all`; callable by name without it, since it only reads). Same as
`sovctx check -`: pass the brief as `text`, get one row per citation (reporter citation, case name or statute citation)
with the node it matched, `status` (`lost footing`, `re-check`, `still stands`, ...), `reading` (`lost-footing` or
`re-check` for a flagged decision, else `null`), `reads` (interprets or cites), `verdict` in words (`lost footing`, or
`re-check: cites the amended statute only`; `repealed` for a statute whose latest change repeals the section), the first
change after the decision, the lag in days and `repealed_on`; several matches come back as `candidates`. Counts:
`decisions`, `flagged` = `lost_footing` + `re_check`, `still_stands`, `statutes`.

`sovctx_why` returns `reading` (`lost-footing`, `re-check`, `review-window` or `null`) for what to tell a person, and
`verdict` for the rule outcome (`lost-footing` whenever a rule fires, so it stays `lost-footing` for a cites-only
decision). Read `reading`. On a statute it adds `statute`: its amendments, a repeal, and the flagged decisions resting on
it, interpreting first. Both fields: [REFERENCE.md](REFERENCE.md#why-a-flag-is-believable).
```json
{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"sovctx_check","arguments":{"text":"See Williams v. Lara, 52 S.W.3d 171 (2001)."}}}
```

Writes (`sovctx_review`, `sovctx_claim`, `sovctx_remember`) are marked `readOnlyHint: false` and go to a private fork in
`store/work/`, never the committed store. Several agents coordinate through leases stored in the graph
(`src/sovctx/coord.py`); the measured effect is in [MEASURED.md](MEASURED.md) and the commands in
[REFERENCE.md](REFERENCE.md#multi-agent-and-multi-session-development-leases-forks).

## Agent working memory (optional)
`harness/` adds `sovctx_ask` (intent, plan, verified answer), code mode, saved queries, and findings published under leases.
Run `make demo-agents`; details in [`harness/README.md`](../harness/README.md). Code mode's measured effect with scripted agents, no model (73 to 14 calls,
115,942 to 32,992 input tokens over 7 tasks), is in [MEASURED.md](MEASURED.md); it was measured before the agent-steps tool
was renamed `sovctx_steps` and has not been re-measured.

## Check it
```bash
printf '%s\n' '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}' '{"jsonrpc":"2.0","id":2,"method":"tools/list"}' | sovctx-mcp
```
