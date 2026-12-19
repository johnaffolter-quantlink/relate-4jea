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
