# Where we stand and what to do next (one list for every thread)

Spec: `openspec/changes/flow-walks/proposal.md`. One branch (`claude/view-names-from-labels`), one open PR (#16, draft).

## Results gathered (latest head, all run locally)
| Check | Result |
|---|---|
| ruff check and format | clean |
| `pytest tests` | 438 passed, 7 skipped |
| `harness` pytest | 108 passed, 2 skipped |
| `ui_check`, `door_check`, `question_check` | all pass |
| `ui_audit` | PASS: 5 font sizes, 3 weights, 1.1% off-grid, 0 clipped, 0 page errors, 280 view states (light/dark, 320 to 1920 px) |
| Forecasts panel at 390 and 1280 px | opens from the palette, focus stays inside, Escape closes, no overflow, no page errors |
| Hosted checks | none reported failing on earlier heads; `PR build` is run by a person |

Screenshots kept in the session scratchpad: panel (light, dark, phone), header at 390 and 1280, forecasts at 390, gateway panels, micro preview.

## Open, ranked
1. **Walk the flows as a user** (this plan): ask, schedule, forecasts; record before, after, change. Gives the regression check and the training data in one go.
2. **Accessibility pass (axe)** on the schedule and forecast panels. `a11y_check.js` exists; extend it to the two dialogs.
3. **Plain error text in the panel** once a schedule calls a model (reasons already exist in `calls.explain_error`).
4. **Off-grid spacing (1.1%)**: `cv-btn` 5px padding and `dl.kv` 14px margins are the biggest groups; tidy in one pass.
5. **Live Federal Register feed**: needs your yes (network helper, host allowlist, cache). Not started.
6. **Per-schedule spend cap** and the morning-brief template (needs a review-queue target).
7. **Plugin into quantlink-main**: needs its own spec; one PR per agent there.

## Consolidation
- Everything above lives in this one branch and PR; no parallel PRs, nothing stacked.
- Cost, schedule and forecast work share one call wrapper, one agent-budget file and one labels file, so threads add rows, not new places.
- Unanswered earlier items (the "loan, KYC and fraud" meaning, the pasted MissionTimeline and ComputerUse components) stay parked until you say.
