# One Agents screen: board, runs table, calendar (aligned from three reference designs)

Spec: this plan. Status: proposed; no code until a go-ahead. One branch, one PR (#16).

## Goal
One place to see and steer what our agents do: who ran, what it cost, what changed, what waits for a person. Patterns come from three
reference designs (Agent HQ, Accounts / Database, Calendar); the build is plain JS in our page, not their React or shell.

## Aligned patterns (one of each, shared)
| Pattern | Used for | Home |
|---|---|---|
| Panel shell (`SOV.panel`) | every dialog: head, close, focus trap, scroll lock | schedule.js (exists) |
| Stat cards, 4 across | spend vs cap, calls today, waiting for review, changed today | new `explorer/agents.js` |
| Board with hover-to-trace | agents → targets → evidence; hover lights one run, rest fades | agents.js |
| Sortable table | runs and schedules: `aria-sort`, second click reverses, one tab stop, arrows, Enter opens | agents.js |
| Detail side tab | a run: before, after, change, cost, Open evidence / Pin to canvas | `SOV.panel` |
| Week grid with now line | next and past runs; drag a run to move its time (keyboard twin: Edit) | agents.js |
| Empty / loading / filtered states | one sentence set, all from labels | labels group `ag` |

## Data (already written, read-only here)
`improve/model-calls.jsonl` (agent, run, purpose, parent, span, cost), `ontology/agent-budgets.json`, `improve/schedule-runs.jsonl`,
`improve/forecasts.jsonl`. Baked at export like forecast cards; nothing leaves the machine.

## Controls (write paths)
- Pause an agent = set its budget to $0 in `agent-budgets.json` through the existing wrapper; shown, never hidden.
- Approve / Decline a waiting run = a line appended to `improve/schedule-runs.jsonl`; no remote call, no GitHub.

## Standards (from the standards note)
WCAG 2.2 AA (target 24 px, drag has a keyboard twin, focus not obscured), ARIA dialog and table patterns, OTel GenAI field names on
trace rows, PROV-O on run records, iCalendar RRULE for the grid's recurrence, SKOS-style labels with language tags.

## Rules kept
Tokens only; type scale 12/14/16/20/28; radii `--r-sm`/`--r-md`; no new font size or weight; labels only from `ontology/ui-bindings.json`
(label coverage test extended to group `ag`); tests only for contract/logic; browser checks at 390 and 1280 px; design audit unchanged.
Ontology: `qa:Agent`, `qa:AgentRun` classes joined to the workspace document with a SHACL shape in the same PR.

## Order
1. Board and stat cards over the cost log (read-only).
2. Runs table with detail tab.
3. Calendar grid for schedules.
4. Pause and Approve/Decline write paths.

## Acceptance
Each step: ruff, pytest, ui_check, door_check, question_check, ui_audit pass; keyboard-only walk works; at 390 px nothing overflows.

## Cost
About 600 lines across `agents.js`, CSS and labels, plus three small Node tests.

## Fourth reference: the Schedule screen (API reference pasted)
Closest match to what we already have. Aligned as follows.

| Their prop or behaviour | Ours |
|---|---|
| `events` (title, start, end as wall time, colour, people with reply, link, agenda, notes) | schedule runs: target, due time (wall time in the schedule's zone), result word, evidence link, what changed |
| `calendars` filter, one per colour | filter by target kind (law, opinion, dataset), colour from tokens, plus a word beside the colour |
| `today`, `now` props | `now` is injected, never read inside the pure core (`nextRuns`, `dueRuns` already take it), so tests are exact |
| Up next: four cards, two when narrower, swipe on phones | next runs strip above the table; keeps the Run it now watch strip |
| Today, This week, range, ‹ › | the calendar view's bar; range label says what it shows; the state is a word, not only colour |
| Meeting window over the app, sheet on phones | `SOV.panel`; at 390 px it rises as a sheet (one CSS rule) |
| Enter opens, Esc closes, focus returns to the meeting | already how `SOV.panel` behaves; the test walks it |
| Reply is a word, not only a colour | a run's result is "changed", "same" or "first look" in words and colour |
| `loading`, `empty`, `onNewMeeting` | the one empty and loading sentence set; New schedule button in the bar |
| All motion stops under reduced motion | already gated; the audit gets a check that fails on any animation that is not |

Added to the order: step 3 (calendar) now also carries the Up next strip and the kind filter.

## Fifth reference: the Task Board (kanban)
Fits the Review queue, not the agents. The agenda already ranks flags (`sovctx agenda`); review and claim are existing write tools.

| Their part | Ours |
|---|---|
| Columns by status | New flag, Looking, Claimed, Settled (a flag is "a source it rests on changed after it", never "wrong") |
| Card: title, priority, two detail lines, status, counts | card: decision or rule, strength and basis, source that changed, age, who claimed it |
| Drag between columns, reorder | drag = claim or settle through the existing review tool, with a keyboard twin (card menu: Claim, Settle) |
| Detail panel (status, priority, labels, assignee) | `SOV.panel`: why path, evidence, Claim, Settle with a note |
| Search, filter by label, compact view | search; filter by domain (law, tax); compact toggle |
| "Show more" per column (50 at a time) | same paging, so a thousand flags stay quick |
| Due dates are the only tinted badges | only strength is tinted (strong / medium / weak), with a word beside the colour |
| Focus returns to the card after the panel closes; Esc to cancel an add | already our `SOV.panel` rule; tested |

Rules kept: moves are writes through `sovctx_review` / `sovctx_claim` only (never by editing `store/sovctx.rl`), read-only by default in the page, and every card quotes strength and basis.
Order: this is step 2b, after the runs table, since it reuses the same table and panel pieces.

## Sixth reference: AI Chat / Double Sidebar
Fits Ask, not the agents. Their chat searches the web; ours answers from the graph, so the "what it read" line shows graph evidence instead.

| Their part | Ours |
|---|---|
| Icon rail that always stays (sections, notifications, settings) | the header and palette already do this; the rail is optional and only if the Agents screen needs a home |
| Chat column with a project switcher | past questions list, grouped by target kind (law, tax, opinion), pinned first |
| One folding line: "searched, read 6 pages, compared" | the answer trace: view picked, query run, rows read, in one folding line (the trace we already record) |
| Answer, then artifacts handed over | answer, then Pin to canvas and Open evidence (the watch strip's buttons) |
| Artifacts open in a work area on the right | `SOV.panel`, or a side tab beside the table on wide screens |
| Streaming answer, tool rows with timings | rows already carry ms; the stream is a local render, no network |
| Sample replies to anything | none: no invented answers; an unanswerable question says so and offers the nearest guide |

Rule kept: the page makes no web search and sends nothing out. If a web-reading agent is ever wanted, it goes through `calls.guarded_post` with the host allowlist and the $0 default cap, after its own spec and your go-ahead.

## Status
Step 1 built: board and stat cards over the cost log (`costs.board`, `explorer/agents.js`, labels group `ag`), opened from the palette ("Agents") and a button in the Schedules dialog. Read-only. Checked end to end: a traced call through `calls.guarded_post` reaches the log, the board data, the export and the page (tests/test_agents_js.py), and in a browser at 390 and 1280 px (palette, hover trace, pin, Escape, both entry points).
Note: the shipped log predates tracing, so "Latest runs" is empty until agents run with a context; the design audit does not open this panel yet.

Step 2 built: runs table (`explorer/runs.js`, `costs.board()["run_table"]`, labels group `ru`), opened from the palette ("Runs") and an "Runs" button in the Agents panel. Sortable columns (`aria-sort`), search and agent filter, pages of 50, one Tab stop with arrow keys, Enter opens a run's calls tree, Back returns to its row. Read-only. Checked: tests/test_runs_js.py (sort, search, paging, keys, data) and a browser pass at 390 and 1280 px (no overflow, no page errors).

Step 2b built: review queue (`explorer/review.js`, `reason.queue()`, labels group `rq`), opened from the palette ("Review queue") and a Review button in the Agents panel. Four columns (New, Looking, Claimed, Settled) over the agenda and active leases; because the dialog is 520px wide the columns are tabs with counts (arrows, Home, End), 50 cards a column with a "more not shown" line, search and a domain filter, and a card opens its reasons with Back to the card. Read-only: Claim and Settle stay in step 4 and go through `sovctx_claim` / `sovctx_review`. Not built: drag, compact view.

Step 3 built: schedule calendar (`explorer/calendar.js`, labels group `cal`), opened from the palette ("Calendar") and a Calendar button in the Schedules dialog. One week as seven day rows (Monday first) in the viewer's zone, a now line on today, Today and previous/next week, a kind filter, and an Up next strip (4 cards, 2 on narrow screens). Each run says its state in words: upcoming, first look, same, changed, failed, not run, paused. It reads the schedules in the page (`SOV.schedules()`), so nothing is baked at export. A run opens its schedule (Edit is the way to move its time); drag is not built. Seven columns do not fit the 520px dialog, so days are rows rather than columns.

Step 4 built: the write paths, as a CLI and not as page writes. `sovctx control pause <agent>` sets the agent's monthly cap to 0 (ontology/agent-budgets.json); `resume <agent> --usd N` needs an explicit positive amount and says when the shared cap still holds the agent local; `approve|decline <run> --by NAME` appends one decision line to improve/schedule-runs.jsonl for a run whose result was "changed" and that nobody has decided (a second decision is refused); `waiting` lists them (`src/sovctx/controls.py`, `tests/test_access_controls.py`). Each command touches one fixed file with no path option, makes no remote call, and never edits store/sovctx.rl. The page (Agents facts, Runs detail) only shows the exact command with a Copy button and the run's decision state; the static page cannot and does not write. Not built: buttons that write from the page (needs a local helper and its own spec), and an MCP write tool.
