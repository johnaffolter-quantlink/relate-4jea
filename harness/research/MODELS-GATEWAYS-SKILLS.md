# Models, gateways, MCP and skills: how the harness lines up (sweep, 2026-12-09)

Rule: local first, remote opt-in. Nothing leaves the machine unless `SOVCTX_ALLOW_REMOTE=1` is set and a provider is named
or configured. Enforced in `src/sovharness/providers.py` (10 tests), not by convention.

## Layers

| layer | what the harness uses | what can swap in |
|---|---|---|
| graph | Relate 1.6 `.rl` file, read-only opens for reads, forks for writes | Neo4j 5.26 over bolt (same Cypher, finkit `--db bolt://`) |
| code mode | `g` typed API in a `python3 -I` child with rlimits | same programs from any model that writes Python |
| tools | MCP server `sovharness.server` (stdio), 20 tools, profiles `code` (8) / default / `all` | any MCP client |
| grounding | `grounding.ground()`: ledger + graph re-run + schema path + freshness -> score, citation-or-abstain | same check for any model: it reads text, not logits |
| model | one `act(system, messages, schema)` call returning a JSON action | registry below |
| skill | `skills/relate-graph-memory/SKILL.md` (Agent Skills format) | Claude Code, Codex CLI, any agentskills.io reader |

## Model registry (`python3 -m sovharness.providers` prints it live)

| provider | where | egress | structured output | source |
|---|---|---|---|---|
| gguf | in process (llama-cpp-python) | none | JSON schema compiled to grammar | used for the recorded runs |
| llama-server | 127.0.0.1:9931/v1 (README default; check `--port`) | none | `--json-schema`, `response_format` | [llama.cpp server README](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md) |
| ollama | 127.0.0.1:11434/v1 | none (keep OLLAMA_HOST on loopback) | `response_format` / `format` schema | [Ollama OpenAI compat](https://docs.ollama.com/api/openai-compatibility), [structured outputs](https://docs.ollama.com/capabilities/structured-outputs) |
| lmstudio | 127.0.0.1:1234/v1 | none | `json_schema`; docs warn < ~7B unreliable | [LM Studio](https://lmstudio.ai/docs/developer/core/structured-output) |
| vllm | 127.0.0.1:8000/v1 | none | guided decoding | [vLLM](https://docs.vllm.ai/en/latest/features/structured_outputs.html) |
| openai-compat | any URL (SOVCTX_LLM_URL); self-hosted LiteLLM fits here | none if loopback, refused if remote and not opted in | `json_schema` | [LiteLLM routing](https://docs.litellm.ai/docs/routing) |
| openrouter | openrouter.ai/api/v1, opt-in | prompt to OpenRouter, then only `data_collection: deny` + `zdr: true` endpoints; `require_parameters: true` so the schema is honoured | `json_schema` strict | [structured outputs](https://openrouter.ai/docs/features/structured-outputs), [provider selection](https://openrouter.ai/docs/guides/routing/provider-selection) |
| vercel | ai-gateway.vercel.sh/v1, opt-in | per-request zero data retention (paid plan) | `json_schema` | [AI Gateway ZDR](https://vercel.com/docs/ai-gateway/security-and-compliance/zdr) |
| anthropic | api.anthropic.com, opt-in, default `claude-haiku-5-5` | prompt to Anthropic | `output_config.format` json_schema; strict tool use | [structured outputs](https://platform.claude.com/docs/en/build-with-claude/structured-outputs.md), [strict tool use](https://platform.claude.com/docs/en/agents-and-tools/tool-use/strict-tool-use.md) |

Notes that change decisions:
- OpenRouter `:free` models: fewer providers and tight rate limits; whether they log prompts was not stated on the page
  read, so the registry never picks them by default ([free router](https://openrouter.ai/docs/guides/routing/routers/free-models-router)).
- Cloudflare AI Gateway's OpenAI-compatible endpoint is marked deprecated for single-model calls; not added
  ([docs](https://developers.cloudflare.com/ai-gateway/usage/chat-completion/)).
- Small local models break on free-form Cypher (recorded run: 6.67 failed statements per episode on Qwen 3B). Schema-constrained
  actions plus saved queries plus the grounding gate are what make them usable, not a bigger prompt.

## In-browser (not built; the WASM page already runs the graph)

- WebLLM: OpenAI-style `chat.completions.create` with `response_format` ([API](https://webllm.mlc.ai/docs/user/api_reference.html)).
- transformers.js v4: WebGPU runtime in browser and Node ([blog](https://huggingface.co/blog/transformersjs-v4)); structured output not documented.
- Chrome Prompt API: `responseConstraint` JSON schema, Chrome 137+ ([docs](https://developer.chrome.com/docs/ai/structured-output-for-prompt-api)).
- Fit: the same `{"tool","args"}` schema and `grounding` rules port to JS; a browser model could drive the page's own
  graph with zero egress. Not done before the deadline; listed as next.

## MCP

- Current revision 2026-07-28 is stateless: no `initialize`, version and capabilities in each request's `_meta`, new
  `server/discover`, `resultType` on every result, `ttlMs`/`cacheScope` on list results, deterministic `tools/list`
  order recommended; Sampling, Roots and Logging deprecated ([changelog](https://modelcontextprotocol.io/specification/latest/changelog)).
- Done: the server answers `server/discover`, accepts stateless requests, adds `resultType`, serverInfo `_meta` and cache
  hints for 2026-07-28 callers, sorts tools, rejects unknown versions with -32022 and the supported list; older clients
  (2025-11-25 and earlier) still initialize as before (2 tests).
- Not used, on purpose: Sampling (deprecated; the harness calls providers directly, which the changelog recommends).

## Skills

- Agent Skills format: folder with `SKILL.md` (`name` <= 64 chars, matching the folder; `description` <= 1024 chars), optional
  `scripts/`, `references/`; name and description load first, body on activation ([spec](https://agentskills.io/specification.md));
  Codex CLI reads `.agents/skills` ([docs](https://learn.chatgpt.com/docs/build-skills.md)).
- Done: `skills/relate-graph-memory/` packages the workflow (ask -> run -> ground -> record -> publish) and points at the
  MCP server and CLI. Same file works in Claude Code (`.claude/skills/`) and Codex (`.agents/skills/`).

Unverified (not on pages read): OLLAMA_HOST default binding, OpenRouter free-model logging policy, WebLLM json_schema
support details, Claude Code skill directory from first-party docs in this sweep.
