# One workspace: Ask, Canvas, Review

Status: slice 1 built (navigation). Slices 2-6 open. Extends `question-trace-flow`.

## Goal
The page has three destinations, Ask, Canvas and Review. Queries, traces, guides, the map, timeline and the rest are views
inside them, not competing navigation. A person can ask, pin the answer to the canvas, see what a change affects, record a
verdict and reuse it, on live Relate results.

## Scope
Reuse what exists: `explorer/wasm_template.html` (shell, `renderCanvas` with undo/redo, groups, persistence and an inspector),
`ontology/ui-catalog.json`, `ontology/query-templates.json`, Relate WASM already bundled in `explorer/vendor/relate-wasm`.
No new framework, no model calls, no second canvas runtime.

## Core requirements
1. **Slice 1 (built).** Nav is Ask, Canvas, Review. Ask holds Question, Templates, Query, Trace, Guides, Chat (not on `file:`) and the
   domain lenses. Canvas holds Canvas, Graph, Map, Model. Review holds Review, Overview, Timeline, Space and time, Alignment, Paths, Agent
   replay. Every old hash (`#timeline`, `#map`, ...) still opens its view. A group with more than 5 views gets a select.
2. **Shared selection.** One selection store (node id set plus hover) read by canvas cards, tables, charts and the inspector; brushing
   never calls the database, it filters rows already in memory.
3. **Pin to canvas.** An Ask answer's rows pin as a connected block carrying the query, parameters and run receipt (rows, ms, transport).
4. **Review loop.** A flag opens its dependency path and sources; a disposition is recorded with its evidence in a receipt, and the
   receipt exports. Write path stays behind the existing read-only/serve split.
5. **Bounded queries.** Every block query is parameterised with a `LIMIT`; `tools/cypher_lint.py --strict` passes.
6. **Virtualized table, viewport culling** for the canvas and long result sets.
7. **Persistence and reuse.** Save and load a workspace (templates, import/export JSON); export findings; context for another agent via MCP.
8. **Quality gates.** `tools/ui_check.js`, `door_check.js`, `question_check.js`, `ui_audit.js` at 320 to 1440 px, both themes.

## Ontology ids
None new. Uses `ontology/ui-catalog.json` (`sovctx-ui-catalog/0.1`); any new block type is added there (rule: extend, don't fork).

## Acceptance checks
Slice 1: `ui_check`, `door_check`, `question_check` pass; screenshots of the three destinations at desktop and phone.
Later slices each add a browser check for their journey (ask -> pin -> impact -> disposition -> export).

## Cost
Slice 1: net 8 changed lines in the template, 3 test updates. Later slices are the bulk of the work and are not started.

## Not done
Slices 2-7 and the P2 agent/MLX workspaces. The three destinations still render the old views inside them; the pinning, shared
selection, receipts and new visualizations (Sankey, heatmap, histogram, scatter) do not exist yet. Nothing here is a measurement.
