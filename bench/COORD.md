# Multi-agent collisions: measured

`PYTHONPATH=src python3 bench/coord_bench.py --seeds 20` (about 3 min, scratch copy of the store, seeds 0-19). Three agents each take 8 of the 146 open root causes in law. Averages over 20 seeds, raw output in `coord-results.json`.

| arm | tool calls | root causes taken twice | decisions touched by 2+ agents | unique decisions covered |
|---|---|---|---|---|
| no coordination (each agent picks from the top 14) | 0 | 10.85 of 24 | 62.0 | 90.1 |
| graph-aware leases (`claim`, kind=edit) | 43.9 (19.9 refused) | 0 | 0 | 119.6 |
| `plan` (disjoint units, one call) | 1 | 0 | 0 | 62.0 |

Reading: without coordination, 45% of the picks duplicate another agent's root cause and 62 decisions are edited by more than one agent. Leases remove all of it, at a cost of about 1.8 claim calls per task (19.9 of 43.9 claim calls were refused and retried, docs/measured/20261210-coordination.json). `plan` also removes all of it in one call but covers fewer decisions here because it balances load across units rather than taking the biggest ones first. Leases catch same-node, depends-on, depended-on-by (within 3 hops) and shared-dependent collisions.

Limits: agents are simulated (seeded random picks near the top of the agenda), not real model sessions; "cost" is tool calls, not tokens. The `bench/README.md` with/without-graph study is separate and showed the graph used more calls per question.

## Forecast backtest
`sovctx forecast <id>` gives the chance a provision is amended again within N months (observed rate, Poisson), how many dependents would flip to stale, and lease collisions for an agent. Backtest (`sovctx forecast x --backtest`): rank 147 provisions by amendment rate before 2020-01-01, take the top 20, check for an amendment after the cutoff: precision@20 = 0.45 against a 0.367 base rate (lift 1.22). Modest: a base-rate model, not a legislative forecast.
