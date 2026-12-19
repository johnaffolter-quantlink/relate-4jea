# One call wrapper (tasks 8, 9, 10)

Goal: every model call, from the decision cascade (`decide.py`) and from the harness (`providers.Client.act`), goes through
`sovctx.calls.guarded_post`, so spacing, retries, the privacy switch, the spend cap and the log are written once.

Rules
- **One privacy switch.** `remote_allowed(flag)` is true if the caller passed `allow_remote` or `SOVCTX_ALLOW_REMOTE=1`. A
  non-loopback host without it is refused before any request is built.
- **Spend cap, default $0.** `SOVCTX_MONTHLY_CAP_USD` (default `0`). Local calls cost $0 and are never capped. A remote call
  is refused when this month's logged spend plus a pre-call estimate would pass the cap. Month = UTC calendar month, summed
  from `improve/model-calls.jsonl`.
- **Prices are data.** `ontology/model-prices.json` holds $ per million tokens by `provider/model`, with a `default` row used
  for an unlisted remote model. The shipped numbers are placeholders to edit to your plan's rates, and every logged cost
  from the default row is marked `estimated`.
- **Retries.** 429 and 5xx and connection errors retry up to 3 times, waiting `Retry-After` when sent, else 1, 2, 4 s, never
  more than 30 s a wait. Anything else (400, 401, 402, 403, 404) fails at once.
- **Stop after N.** After 3 failed calls in a row to one host the wrapper refuses that host for 60 s, so a broken key does
  not spend a whole queue.
- **Spacing.** One call at a time per host, at least `min_interval` seconds apart (default 0.5 s remote, 0 local).
- **Log.** Each call appends: `at, stage, provider, model, host, tokens_in, tokens_out, ms, attempts, cost_usd, estimated, ok, error`.
  Old readers keep working (`chars_in`/`chars_out` stay).
- **Plain errors.** `explain_error` maps to six kinds a person can act on: `remote_refused`, `cap`, `rate_limit`,
  `plan_needed` (401/402/403), `offline`, `bad_answer`. The schedule panel shows the text, never a status code.

Ontology: no new term. The price table and cap are configuration data; they join the graph with the workspace document.
Acceptance: `tests/test_calls.py` covers refusal, cap, retry with `Retry-After`, circuit, cost maths, log shape, error map.
