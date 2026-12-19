# Cost tracing across agents, and the first in-store micropredictions

Status: built for review. Slice chosen: in-store datasets only, no network (the live Federal Register feed still needs your go-ahead).

## Cost tracing
Every model call already goes through `sovctx.calls.guarded_post` and is logged. Now each row also says **who**:
`agent`, `run`, `purpose`, `span`, `parent`, set once around a unit of work with `calls.context(agent=, run=, purpose=)`. Nested
blocks keep the outer run and record it as the parent, so a run reads as a tree. Work that costs nothing (a rule, a forecast,
a schedule's graph read) is traced with `calls.record_local`, so every agent shows up with $0 and its time.

Agents wired: `decide` (the cascade, one run per flag), `schedule` (the closed-page helper, one run per window),
`forecast` (micropredictions), `agent-a` and `agent-b` (the live harness episode, run = condition and seed).

- **View:** `sovctx costs [--by agent|provider|model|stage|day|run|host] [--month YYYY-MM|all] [--budgets] [--run <id>] [--json]`.
  Totals show what share of the cost is only an estimate (a model priced from the default row).
- **Per-agent budgets are data:** `ontology/agent-budgets.json`, monthly USD per agent on top of the global cap. Shipped at $0
  for every agent, so nothing remote spends until you raise a number. A call over its agent's budget is refused as `cap`.
- Old log rows without tracing show as agent `unknown`.

## Micropredictions, first slice (`sovctx micro`)
- `ontology/datasets.json`: the registry (data). Three in-store yearly series: statute amendments, opinions decided, opinions outdated.
  Each has licence, citation, unit, cadence, and `kind` (`count` forecasts the value, `level` forecasts the change).
- `sovctx.micropredict`: naive, drift and trailing-mean methods, each with a split-conformal 80% band; the method with the best
  back-test interval score wins; skill is 1 - score / naive score. A forecast is hashed (sha256 of canonical JSON), committed once
  per dataset and period to `improve/forecasts.jsonl` (git-ignored), and later scored by an appended resolution record; an edited
  forecast fails its hash and is never scored. Counts are clamped at 0.
- Honest flag: when back-tested coverage is more than 15 points under the stated level, the forecast says **"band is too narrow
  here, trust it less"**. On these small annual series all three trip it (45% to 64% against 80%), which is the real result.
- Forecast cards are on the page (palette "Forecasts", and a button in the Schedules dialog): `explorer/forecasts.js`, data baked at export by `micropredict.cards`.
- Not in this slice: a live feed, the leaderboard, a model-based method.

Ontology: no new term yet; `Dataset`, `Forecast`, `Agent`, `CostSpan` register with the workspace document, as with `Schedule`.
Acceptance: `tests/test_costs.py`, `tests/test_micropredict.py`.
