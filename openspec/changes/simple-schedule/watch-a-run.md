# Watch a run: using the owner's ComputerUse view for "Run it now"

The owner holds the licence for the `ComputerUse` component and also builds an own version. This note says what to take from it
for the schedule panel. Nothing is copied into the repository yet.

## What maps
| ComputerUse part | Our use |
|---|---|
| agent mark + name | the schedule (or "Your assistant") |
| model + logo | the provider from `providers.registry()` and a Private / Cloud chip |
| status chip (Working / Done / Stopped / You're in control) | run state; "Stopped" shows the plain-language reason |
| steps + current | run phases: Load rows, Compare with last time, Ask the model (only if cloud or local model allowed), Save the receipt |
| Take over / Hand back | Pause / Resume; "Take over" = run this one by hand |
| progress ring and one shimmering line | the whole footer; it is the only thing a non-technical person has to read |

## What does not map
- The fake browser window and the agent cursor: a scheduled run drives no browser, so they are left out.
- Its type sizes (10, 11, 11.5, 12, 13 px), its radii and its `--aui-*` tokens: this page allows five type sizes and uses
  its own tokens (`--t-sm` 12 px, `--r-sm` 4 px). The view is rebuilt on those, not pasted.

## Rules
- Steps and labels come from `ui-bindings.json` (group `sched`), not from the component.
- "Run it now" shows exactly what would leave the machine before any cloud call (see `provider-notes.md`, item 12).
- A failed step reads in words ("Your plan doesn't cover this model"), never a status code.
- Reduced motion turns the shimmer off; the step list stays in the page for screen readers.

## Task
Add task 13 to `tasks.md`: build the watch strip from the page's own tokens, driven by run phases (P1).
