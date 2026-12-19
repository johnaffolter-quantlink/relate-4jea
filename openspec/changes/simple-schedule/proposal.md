# Simple schedule: set up and schedule any workflow with a few clicks

A person with no technical background can configure and schedule any saved workflow (a question, a canvas block, a
review queue, a template run) from the page, without seeing cron, JSON or Cypher.

## Goal
Pick a thing, pick how often, pick what to do with the result, press one button. The page says back, in words, what will
happen ("Runs every weekday at 9:00 and tells you when a decision changes").

## Scope
- One "Schedule" button on every runnable item (Ask answer, Canvas block, Review queue, template). It opens one panel.
- Four plain choices, each a row of large buttons, no free text required:
  1. **What**: the item (prefilled from where the button was pressed).
  2. **How often**: Once, Every day, Every weekday, Every week (+ day buttons), Every month. A time picker with 15-minute steps.
  3. **When something changes**: Tell me only if the result changed (default) / Tell me every time / Save quietly.
  4. **Where to put it**: Review queue (default) / a Canvas block / a file download.
- A live sentence summary, a "Run it now" test, a list of schedules with Pause / Edit / Delete, and the next three run times.
- Templates: "Every morning brief", "Weekly change report", "Watch this decision" (one click, then adjust).
- Keyboard and screen reader complete; works at 320 px; labels come from `ui-bindings.json` (group `sched`), not from the page.

## Honest limits (shown on the panel, not hidden)
The explorer is an offline page with no server. A schedule is saved as data in the workspace and runs when the page is
open ("catch up on open" runs every missed run once and says so). For runs while the page is closed, the panel offers
"Run when my computer is on": one button downloads a small helper that calls `sovctx run-due` (a local command the repo
already ships a pattern for) on the person's own machine. No account, no cloud, no model calls.

## Not in scope
Cloud schedulers, email or push delivery, calendars, accounts, sharing a schedule between people (needs the Hybrid task 12).

## Ontology and contract ids
New `sovctx-schedule/0.1` (file envelope: `id`, `target` (a catalog block id or statement id), `rule`, `onChange`, `sink`,
`paused`, `lastRun`, `lastDigest`). The `Schedule` graph term and its shape wait until schedules join the workspace document
(`workspace-journeys` task 7): `sovctx.jsonld` and `sovctx.ogs.yaml` are generated from the store, so a hand edit would be lost.
Until then the envelope validator (`validateSchedule`) is the check: target is a node, rule parses, sink is one of three. Label terms in `ui-bindings.json` group `sched`. The "rule" is
stored as a small structured value (`{every:'weekday', at:'09:00'}`), never a cron string; cron is only generated for the helper.

## Line and dependency cost
No runtime dependency. About 250 lines of JS in `explorer/schedule.js`, about 60 lines of Python for `run-due`, labels as data.

## Acceptance
- A first-time user schedules "Weekly change report" in four clicks and no typing (browser check, keyboard only, at 390 px).
- The summary sentence matches the stored rule for every option (table test).
- "Run it now" and a catch-up run produce the same row ids as running the statement by hand (receipt digest equal).
- Pause stops runs; Delete removes it from the workspace file; both survive reload.
- `make test`, `make ui-check` pass; no new font size beyond the audit limit; axe-clean.
