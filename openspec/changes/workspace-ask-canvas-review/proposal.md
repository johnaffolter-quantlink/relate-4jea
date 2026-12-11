# One workspace: Ask, Canvas, Review

Status: slice 1 (navigation) and slice 1b (Landscape renderers) built. Slices 2-7 open. Extends `question-trace-flow`.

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
1b. **Landscape (built).** The Canvas destination has a Landscape view that draws every node and link (3,022 and 6,344 here) with three
   renderers behind one interface: Canvas 2D, WebGL on three.js r170 (vendored, MIT, loaded only when chosen), and the existing SVG
   views for small neighbourhoods. Capability detection picks the backend (auto: WebGL from 1,500 nodes, else Canvas 2D); a missing or
   lost WebGL context falls back to Canvas 2D with a visible note. Layout (force-directed, grid repulsion) runs in a Web Worker built
   from the same functions the node tests run, with a main-thread fallback. Pan, zoom, hover and picking use an in-memory grid, so
   no database call happens while the pointer moves; the only reads are two parameterised `LIMIT $lim` queries on open and one
   detail query per selection. Keyboard: arrows pan, +/- zoom, 0 fit, N/Shift+N step through neighbours, Enter opens, Escape clears.
   Selection goes through a shared store (`Landscape.selectionStore`) other views can subscribe to. WebGPU and OffscreenCanvas are
   detected and reported, not used.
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

## Landscape checks
`node tools/landscape_check.js` (pure: layout, grid, view maths, store) and `--browser` (both renderers at 1440 and 390 px: zoom, pan,
click-select, N, Escape, search, no horizontal scroll, median draw time under 16 ms). Draw time is JavaScript time per frame in headless
Chromium with software GL, not GPU time and not a frame rate.

## Landscape: timeline, overlays, bound templates (built)

- **Timeline.** A year histogram of dated nodes with decisions flagged by year-end as a line, an as-of slider, Play and Latest. Moving the date hides nodes that did not exist yet and flags a decision from the first amendment of its statute after the decision date. The date model is compared with the stored flags and the counts are shown (291 flagged by both, none by only one side, over 2,065 links).
- **Overlays.** Flagged links, recent changes (last 365 days before the as-of date), impact of the selection (hops 1 to 4, capped at 5,000 nodes). Colour by domain, kind, age or risk, with a legend.
- **Analyses.** What outdated the most decisions, most relied-on statutes, flagged-over-time, bridges across three or more domains, model-vs-store agreement. Table rows and lists are refs: a click selects that node on the canvas.
- **Generative UI.** Labels, controls, legend, analyses and the detail panel are specs in `ontology/landscape-ui.json` (`sovctx-landscape-ui/0.1`), drawn by `uiRender` from the catalog. New catalog components: `Control`, `RefList`, `Legend`, and `Table.refs`. Bindings are `{{path|format}}`, `$each`, `$if`, resolved by path lookup with no eval; one `$state` store (as-of, colour, layers, hops) is read and written by the controls, the timeline and the canvas.
- **Bindings in the graph.** The page loads the file into a second Relate in the tab (`UiTemplate`, `UiQuery`, `UiState`, `UiLabel`; `USES_QUERY`, `BINDS_STATE`) and reads templates, queries and labels back with Cypher. It is separate from the committed store and from the data graph, so no counts or search change. Persisting it in `store/sovctx.rl` would need ontology changes and is not done.
- **Checks.** `tools/landscape_check.js` covers time, impact, colour modes, bindings, `$state`, template validation against the catalog, and in the browser: scrub the date, colour modes, row click selects, impact, bindings table, Play/Pause.
- **Not done.** State is not saved between visits. Draw times are JavaScript time in headless software GL, not GPU time. The in-tab graph is not in the committed store.

## Local plus mesh (asked, not started)
A hybrid where the page runs Relate locally (WASM, already offline) and can also join other nodes over the read-only Bolt/HTTP/MCP
servers in `compose.yaml` and `sovctx.serve`. Needs a decision: what the mesh is (peer nodes sharing packs? a shared read-only server?),
and a Relate image (none is published; compose expects `relate:1.6.0` built from source). Docker's daemon can start in this
environment; nothing was run in it.

## Not done
Slices 2-7 and the P2 agent/MLX workspaces. The three destinations still render the old views inside them; the pinning, shared
selection, receipts and new visualizations (Sankey, heatmap, histogram, scatter) do not exist yet. Nothing here is a measurement.
