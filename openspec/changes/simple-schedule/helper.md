# Local helper: runs due schedules while the page is closed (task 6)

Goal: a schedule still runs when the browser is closed, with nothing leaving the machine and nothing installed without you.

Shape
- The page cannot write to disk, so the hand-off is one file. In the schedule list, **Save schedules file** downloads the
  envelope (`sovctx-schedule/0.1`); you put it at `improve/schedules.json` (or set `SOVCTX_SCHEDULES`).
- `sovctx run-due` reads that file, finds what is due (same rules, same catch-up-once, same time-zone and daylight-saving
  behaviour as the page), reads the store **read-only**, compares the evidence digest with the last run, and writes the
  result back into the file (atomic replace) and one line per run to `improve/schedule-runs.jsonl`.
- In the list, **Bring in results** reads that file back: runs the page does not have yet are merged by run id, so a run
  is never counted twice whichever side did it.
- `sovctx run-due --print-cron` prints a one-line cron entry and a launchd snippet. It installs nothing.
- Same digest on both sides: SHA-256 of the canonical JSON of the facts, so the page and the helper agree on "no change".
- No model call. When schedules start to call a model, they go through `sovctx.calls` (spend cap default $0).

Honest limits: runs only while the computer is on and the cron entry exists; a missed window catches up once, like the page.
Two sessions on one file: a lock file stops two helpers from running at once; the page never writes the file.

Ontology: no new term (see proposal). Acceptance: `tests/test_schedule_run.py` (rule parity with the page's JS across the
2026 New York clock changes, digest parity, idempotence, lock, merge) and the page merge in `tests/test_schedule_js.py`.
