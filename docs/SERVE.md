---
title: Serve the store (MCP, HTTP, Bolt)
description: "Serve the store over MCP, HTTP and Bolt"
type: how-to
status: stable
verified: 2026-12-10 on d7d0389
prerequisites:
  - docs/MAP.md
related:
  - docs/OPERATE.md
  - docs/DEPLOY.md
  - docs/TRACE.md
---
# Serve the store (MCP, HTTP, Bolt)

Everything here is optional. The main path for judges stays the single file: `explorer/standalone.html` or `make app`.
Serving needs the Relate CLI 1.6.0 (`curl -sSfL https://relatedb.ai/install.sh | bash`). We pin 1.6.0; see [OPERATE.md](OPERATE.md) before upgrading.

## Which MCP server to use

| You want | Use | Tools |
|---|---|---|
| Plain Cypher over the graph, any question | `relate serve --mcp stdio` (Relate's own server) | `read_cypher`, `get_schema`, and `write_cypher` when not read-only |
| Answers in our words: flags, root causes, trust badge, review queue | `sovctx-mcp` (ours) | 12 core tools (`SOVCTX_TOOLS=all` for 50) |

Run both. Relate's server is the open door for questions we did not plan for; ours adds the checks (Trust badge, "Check this") and the shared memory. Neither ever writes the committed store.

### Claude Code config (`mcp.json` in the repo root, already shipped)

```json
{
  "mcpServers": {
    "sovctx": { "command": "sovctx-mcp" },
    "relate": {
      "command": "relate",
      "args": ["serve", "--mcp", "stdio", "--read-only", "--safe", "--database", "store/sovctx.rl"]
    }
  }
}
```

Or from a shell: `claude mcp add relate -- relate serve --mcp stdio --read-only --safe --database store/sovctx.rl`.

- **Judges and read-only agents:** `--read-only`. `write_cypher` is not listed and every write fails.
- **An agent that may write:** point it at a copy (`relate clone store/sovctx.rl store/work/agent.rl`), drop `--read-only`, keep `--safe`. Never give a writable server the committed store.

### What we checked (Relate CLI 1.6.0, scratch copy of the store)

Full output: [serve-verify.txt](serve-verify.txt).

```
read-only + --safe   tools/list -> read_cypher, get_schema
read_cypher          MATCH (o:Opinion)-[:RESTS_ON {stale: true}]->(:Statute)
                     RETURN count(DISTINCT o) AS flagged_decisions  -> 220   isError: false
write via read_cypher                                           -> isError: true
                     "Only MATCH queries are allowed for read-query"
writable + --safe    tools/list -> write_cypher, read_cypher, get_schema
```

### Refusals look the same in both servers

A refused call comes back as a normal tool result with `isError: true` and a plain sentence, not a protocol error, so the agent can read it and try again. Ours does the same: a finding with no evidence returns `isError: true`, kind `ungrounded`, and says what to check.

## HTTP Query API

```bash
relate serve --http 7474 --database store/sovctx.rl --read-only
```

On first start Relate writes the credential (`relate:<token>`) to `store/sovctx.rl.auth-token` (mode 600, reused on restart; ignored by git). `RELATE_AUTH=user:password` or `--auth` sets your own instead. One real question, the 220 flagged decisions:

```bash
curl -s -u "$(cat store/sovctx.rl.auth-token)" \
  -H 'Content-Type: application/json' \
  -d '{"statement": "MATCH (o:Opinion)-[:RESTS_ON {stale: true}]->(:Statute) RETURN count(DISTINCT o) AS flagged_decisions"}' \
  http://127.0.0.1:7474/db/neo4j/query/v2
# {"data":{"fields":["flagged_decisions"],"values":[[220]]}, ...}
```

What we saw: no credential gives 401; a write on the read-only server gives HTTP 400, code `42N18`. Parameters work (`"parameters": {...}`). The endpoint is the Neo4j Query API v2 shape, so Query-API clients should work unchanged; we tested curl only. (Hosted Neo4j Browser over Bolt was refused in an earlier test, so it is not a judge step.)

**Page live mode:** reads can call `/db/neo4j/query/v2` directly; keep `python3 -m sovctx.serve` (`/api`) only for our own actions: Confirm / Dismiss, chat, demo. Not wired yet.

## Bolt

`make browse` serves read-only Bolt on 127.0.0.1:7687. Not re-tested in this pass.

## Security, in short

- One credential covers every surface (HTTP, Bolt, MCP over HTTP). Use the generated token file; never paste the token into code, docs or chat. `*.auth-token` is in `.gitignore`.
- Keep the default bind, 127.0.0.1. Serving to other machines needs a TLS proxy in front (Caddy, nginx); Relate itself speaks plain HTTP.
- Serve read-only for judges and demos.
- Our page server does the same: 127.0.0.1 only, Host and Origin checks, and `--read-only` (or `SOVCTX_READ_ONLY=1`) refuses Confirm / Dismiss with "this server is read-only, so nothing was saved".

## Docker (optional, not run by us)

`compose.yaml` serves the store read-only on Bolt, HTTP and MCP, ports bound to 127.0.0.1, `DO_NOT_TRACK=1`, auth required. There is no published Relate image: build one from the Relate source and tag it `relate:1.6.0` first. We have not run this file.

See also: [OPERATE](OPERATE.md), [DEPLOY](DEPLOY.md), [TRACE](TRACE.md). Terms: [GLOSSARY](GLOSSARY.md).
