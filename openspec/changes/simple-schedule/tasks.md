- [x] 1 Labels (group `sched`); `Schedule` graph term deferred (see proposal); `sovctx-schedule/0.1` envelope and validator (P0)
- [x] 2 Rule model + plain-language summary, with a table test over every option (P0)
- [x] 3 Schedule panel: four button rows, live sentence, Run now, next three times (P0)
- [x] 4 Schedule list: Pause / Edit / Delete; three one-click templates (P0)
- [x] 5 Runner in the page: run when open, catch-up once per missed run, change detection by result digest (P0)
- [x] 6 `sovctx run-due` (read-only, locked, idempotent; `--print-cron` installs nothing), Save schedules file / Bring in results in the list; digest and next-run parity with the page tested (P1). Found and fixed on the way: a time skipped by the spring clock change ran an hour early in the page
- [~] 7 Browser checks (done: keyboard, 390 px and 320 px, one theme; open: dark theme, axe): keyboard only, 390 px and 320 px, both themes, axe (P1)
- [x] 8 One call wrapper for every model path (`sovctx.calls.guarded_post`; decide and harness use it): spacing, `Retry-After`, capped backoff, stop after N failures; one privacy switch `remote_allowed` (the harness's `check_allowed` still guards provider choice; merging it is open) (P0)
- [x] 9 Log tokens, provider, duration and cost per call; monthly cap per schedule, default $0 (P0)
- [~] 10 Plain-language error map done (`explain_error`, six kinds); showing it in the schedule panel waits for model schedules (P0)
- [x] 11 Run ids, Web Lock, catch-up once, zone-aware next-run times with a daylight-saving test (P0)
- [ ] 12 Evaluate the typed-decision API against recorded flags before using it (P2)
- [x] 13 (done in the panel and the list: phase line, progress bar, result, Pin to canvas / Open evidence; no agent chip yet) Watch strip for "Run it now": agent/provider chip, phase line, progress ring, Pause / Run by hand, on the page's own tokens (P1)

Note: the template "Every morning brief" needs a review-queue target, not one item, so it is deferred; the two shipped templates watch one item.
