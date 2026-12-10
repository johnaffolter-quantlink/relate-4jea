# sovctx tools for the Vercel AI SDK (opt-in)

Four read-only tools over `store/sovctx.rl`, backed by Relate's Node.js client. They follow Relate's [Vercel AI SDK guide](https://relatedb.ai/docs/guides/integrations/vercel-ai-sdk/).

| tool | input | what it does |
|---|---|---|
| `schema` | none | node and relationship types with their properties, read from the engine |
| `dependents` | node id | everything that rests on that node, with hop count and whether a link is stale |
| `staleSupport` | domain (optional) | records whose support changed after they were decided |
| `readGraph` | Cypher + `$params` | the fallback for model-written Cypher: planned with `EXPLAIN` first, run only if the plan is a pure read (`"r"`) |

The guards:
- the store handle is read-only, so the engine refuses any write;
- `readGraph` refuses any plan that isn't a read;
- results are capped at 50 rows and 300 characters per string, so a statute's full text can't flood the model.

Engine errors come back as data, so a model can fix its own query.

```bash
cd examples/ai-sdk && npm install
npm run check    # each tool called the way the AI SDK calls it: no model, no key, under 1 s
npm run ask -- "What rests on Tex. Tax Code § 151.051, and which of it is stale?"   # optional, local model
```

`npm run check` exits 0 only if all of these hold:
- the write through `readGraph` is refused;
- a write sent straight to the handle is refused by the engine;
- the node count is unchanged (3,023 before and after).

`ask` uses an OpenAI-compatible endpoint: `SOVCTX_LLM_URL` (default Ollama on 127.0.0.1), `SOVCTX_LLM_MODEL`, `SOVCTX_LLM_KEY`. As everywhere in sovctx, a remote URL needs `SOVCTX_ALLOW_REMOTE=1`. Behind a proxy, also set `NODE_USE_ENV_PROXY=1`.

We measured three runs on a free hosted model (`nvidia/nemotron-3.5-lightning:free`, $0):
- the model chose `dependents` (and sometimes `staleSupport`) over raw Cypher;
- it cited real node ids and answered correctly (12 dependents, none stale);
- it used 3,946 to 13,351 tokens.

Before strings were capped, one run spent 555,574 tokens.

Choosing between doors: use MCP (`mcp.json`) for any MCP host. Use these tools when your app already runs the AI SDK in Node.js.
