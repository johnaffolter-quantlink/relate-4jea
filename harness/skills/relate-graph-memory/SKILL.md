---
name: relate-graph-memory
description: Use when answering or recording whether a statute, filing or study is still reliable from the sovctx Relate graph, or when several agents share that work. Ask, run saved queries, ground every claim, record findings, publish under leases.
license: MIT
compatibility: Needs python3, relate-db 1.6 and the sovctx store; MCP server sovharness.server or the CLI below.
---

# Relate graph as working memory

The graph is the source of truth and the shared memory. Never state a number, date or name that a tool did not return.

## Steps
1. Ask: `sovctx_ask {question}`. It picks an intent, runs its plan and returns facts plus the plan.
2. More detail: `sovctx_api {query}` to find `g` methods, then `sovctx_run {code}` (read-only, row cap 100, 25 s).
   Reuse first: `sovctx_queries {text}` then `sovctx_run {query: <id>, params}`.
3. Ground before you say it: `sovctx_ground {text, subject}`. Verdict `abstain` means drop or fix every claim it lists.
   Draft answers: `sovctx_ask {question, draft}` returns `grounding` with a badge and a why-trust path.
4. Record: `sovctx_finding {id, text}`. Ungrounded findings are refused (exit 6, kind `ungrounded`).
5. Share: `sovctx_publish` merges your fork under leases; nodes another agent holds come back as collisions.
   Before starting, `sovctx_context {ids}` shows what others covered or hold.

## Rules
- Citation or abstain: if a claim has no row behind it, say you do not know.
- A flag means re-check, not wrong. Finance output is a reliance and risk signal, never a return or trading claim.
- Models: local first. Remote providers need `SOVCTX_ALLOW_REMOTE=1` (see `python3 -m sovharness.providers`).

## CLI
- `python3 -m sovharness.server --db store/sovctx.rl` (MCP stdio; `SOVCTX_TOOLS=code` for the 8 harness tools)
- `python3 -m sovharness.grounding --db <store> --subject <id> --text "<claim>" [--evidence rows.json]`
