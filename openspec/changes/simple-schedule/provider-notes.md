# Provider calls a scheduled run depends on: what the code does today, and what a schedule needs

Read from the code on 2026-12-19 (files named below). Nothing here is measured against a live provider; the Vercel decision-API
row comes from a pasted summary and is unverified until its doc is read.

## The calls that exist
| Path | File | Used for | Retry / limit today | Temp |
|---|---|---|---|---|
| Model client, 10 providers (gguf, llama-server, ollama, lmstudio, vllm, openai-compat, openrouter, vercel, anthropic) | `harness/src/sovharness/providers.py` `Client.act` | agent actions with a forced JSON schema | none; one 300 s timeout | 0.7 default |
| Decision cascade (rules, openai, anthropic) | `src/sovctx/decide.py` `_post` | propose a verdict for a flag; a person still decides | none; 30 s timeout | 0 |
| Per-host limiter | `harness/src/sovharness/setup.py` | data APIs and key checks | per-host spacing, `Retry-After` on 429/503, 2 retries | n/a |
| SEC bulk download | `tools/sec_holders_store.py` | holder data | 1 request/s, backoff on 403/429/5xx, resumable | n/a |
| Local chat endpoint | `src/sovctx/agent.py` `answer_model` | the page's chat | none | n/a |

## Nuances found (each one changes the design)
1. **Four HTTP paths, four retry behaviours.** Only the data-API paths back off; both model paths fail on the first 429. A
   schedule must go through one wrapper with spacing, `Retry-After`, capped backoff and a stop after N failures.
2. **Two privacy switches.** `providers.check_allowed` reads env `SOVCTX_ALLOW_REMOTE=1`; `decide.py` takes `allow_remote=True`.
   They can disagree. The schedule has one plain choice ("Stay on this computer" / "Allow cloud, nothing kept") that sets both.
3. **A browser page cannot set env or hold a key.** Keys are env only (correct). So a schedule that calls a model runs through
   the local helper; a schedule the page runs alone is graph queries and rules only. The panel says which one it is.
4. **Temperature differs.** `Client.act` defaults to 0.7; the decision stages use 0. Change detection by digest must hash the
   graph rows (deterministic), never model text. Scheduled model calls use temperature 0 and a seed where supported
   (the Anthropic body has no seed).
5. **No cost record.** `model-calls.jsonl` stores characters, not tokens, provider, duration or cost, though `read_response`
   already returns token counts. A schedule needs a monthly spend cap (default 0) and a "this cost $X" line, so log tokens.
6. **Failure shape.** `parse_action` returns `{"tool":"invalid"}`; `decide._parse` raises on a bad verdict. A scheduled run
   maps both to "needs your eye" and never crashes the list.
7. **Zero-data-retention is plan-dependent.** The Vercel route needs a paid plan or credits; OpenRouter `:free` models were
   deliberately never defaulted (tight limits, logging unstated). A 402/403 must read in plain words, not as a status code.
8. **No fallback order.** `choose()` picks one provider and never silently goes local to remote (right). A schedule lets the
   person order "private first, then cloud" only if they allowed cloud.
9. **Catch-up and double runs.** A laptop that sleeps misses runs: run once per missed schedule, say so. Two tabs must not both
   run: use a Web Lock, and give every run the id `scheduleId + dueTime` so a repeat is a no-op.
10. **Time.** Store the rule in the person's local time and zone; compute next runs with the zone database (daylight-saving days
   have a 23- or 25-hour day; a 02:30 run may not exist).
11. **Typed decisions.** The Vercel AI Gateway decision API (boolean, choice, score) matches the cascade's verdict + confidence
   shape. Unverified: read its doc and evaluate on the recorded flags before wiring it in.
12. **Show what leaves the machine.** `decide._prompt` sends only the proof. "Run it now" previews exactly that text before any
   cloud call.

## Elements the schedule UI needs from this layer
Privacy choice (2 buttons) and a Private/Cloud chip; spend cap (default $0); last run with a plain result (changed / unchanged /
needs your eye / failed: reason in words); next three run times; "what is sent" preview; one-click retry; a list-level pause-all.
