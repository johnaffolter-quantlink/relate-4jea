# Flow walks: use the app like a user, and keep the before, after and change as training data

Spec: this plan. Status: proposed (needs a go-ahead before code).

## Goal
Walk each real flow (ask, canvas, review, schedule, forecasts) with Playwright, the way a person would. Each step records what the
page looked like before, what was done, what it looked like after, and what changed. The records are organised, repository-owned
training and test data, and the same walk is a regression check.

## Scope
- A flow is a small data file (`flows/<name>.json`): ordered steps, each an action (click, type, key, drag) by role and label.
- A runner (`tools/flow_walk.js`) plays a flow headless, and writes one record per step to `improve/flows/<name>.jsonl` (git-ignored).
- A record: step id, action, before and after (accessible-name tree digest, focus, URL hash, visible text digest), the diff, ms.
- An agent can drive the same flow through the same runner (`calls.context(agent="flow", run, purpose)`), so cost tracing applies.
- Export: `sovctx flows export` builds a reviewed corpus from repository text only (no page of the web, no user data).

## Out of scope in this slice
Artifacts, IDE and GitHub hooks inside the app (second slice, after the records prove useful); no workflow or build triggers.

## Core requirements
1. A flow file is data; labels come from `ontology/ui-bindings.json`, never hardcoded text.
2. Records are deterministic: same flow, same page, same digests.
3. A failed step stops the walk and records the failure with a screenshot path, not a guess.
4. Nothing leaves the machine; the corpus has a licence and citation line per source file.

## Ontology ids
`ql:`/`qa:` terms: none new in this slice. A `Flow` and `FlowStep` class join the workspace document in the second slice, with a SHACL shape.

## Acceptance checks
- Walk "ask a question" and "schedule a check" at 390 and 1280 px; records match on a second run.
- A changed label shows as a diff in the record.
- `ruff`, `pytest`, existing UI checks pass; no new font size.

## Cost
About 250 lines: runner, digest helper, one export command, two flow files, two tests.
