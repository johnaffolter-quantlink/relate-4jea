# Change: add-code-mode-intent

Owner: J (requester). Builder: harness thread. Target: sovctx (hand-off to build thread).

## Why
Agents answer reliance questions with many small tool calls; every intermediate result lands in the model context. Published results:
Anthropic code-execution-with-MCP (150K -> 2K tokens), Cloudflare Code Mode (2,500 endpoints in ~1K tokens), CodeAct (+20% success).
The chat router picks one tool and summarizes its first row, so multi-part questions ("is this still good law, and since when?")
get partial answers with no check that the answer addressed the question.

## What
1. Code mode: a typed, read-only Python API over the graph (`g`), a restricted runner (AST allowlist, no imports, no dunders,
   child process with CPU/memory limits, output cap), and two MCP tools: `sovctx_api` (search the API, progressive disclosure) and
   `sovctx_run` (execute a program, return only `result`).
2. Intent alignment: a closed intent catalogue grounded in ontology classes, slot extraction, one plan per intent (a code-mode
   program), and a deterministic verifier that checks an answer covers the intent's required slots, cites ids that exist,
   and states staleness whenever it cites a provision.
3. MCP surface: `structuredContent` + `outputSchema` on new tools, resources (`sovctx://api`, `sovctx://intents`), a prompt (`reliance-question`).

## Not in scope
Real sandbox isolation (no network namespace); model-written programs are not benchmarked here (scripted agents; see bench/README).
