# Workspace journeys: Ask, Canvas, Review end to end

The explorer already names Ask, Canvas and Review (`GROUPS` in `explorer/wasm_template.html`), but they are separate views.
A question's answer cannot be pinned to the canvas, a canvas block does not carry its query, and a review disposition is
not tied to the evidence it was made on. This change connects them and adds a shared workspace document.

## Goal
Six journeys work in the browser against the committed store through the bundled Relate WASM, with no network:
ask, explore the answer, pin it to the canvas, investigate a change, record a disposition with a receipt, save and reuse.

## Scope
- One shell: three destinations (Ask, Canvas, Review). Query, Trace, Templates, Replay, Model and agents become modes
  or inspector tabs inside them. Old hashes keep working.
- One selection store shared by every view (entity ids, time range, brush). Pointer movement reads memory, never the database.
- Canvas blocks are `ui-catalog.json` components (the single component contract) bound to a bounded, parameterised Cypher
  statement. A block stores its statement, parameters, row count and the time of its last run.
- Review: queue (from `agenda`), comparison of two as-of states, disposition, and a receipt that names the statement,
  parameters, row ids and strength it was decided on.
- Workspace document (see `design.md`): layout, selection history, annotations and dispositions as a CRDT; graph facts stay in Relate.
- Visualisations bind to query results: graph, timeline, scatter, heatmap, Sankey, histogram. Culling for the canvas,
  virtualised rows for tables.

## Not in scope here
Agent and MLX benchmark workspaces (P2), cloud sync, accounts, model calls. Visual specs of the four named visualisations are
design specifications, not live measurements, and are labelled so on the page.

## Ontology and contract ids
`sovctx-ui-catalog/0.1` (extended, not forked); `page-slots/0.1`; new `sovctx-workspace/0.1` (file envelope) and
`sovctx-receipt/0.1`. Relate stays the only graph store; `ontology/sovctx.jsonld` gains `Disposition` and `Receipt` terms.

## Line and dependency cost
No runtime dependency by default (repo convention: stdlib + pyyaml + relate-db). The CRDT layer needs Yjs and lib0, vendored
under `explorer/vendor/` like `relate-wasm` so it works offline. That is a decision for the owner: approve the vendored
pair, or ship the workspace document as plain JSON with a last-writer-wins merge until then (tasks 7 and 8 are marked so).

## Acceptance
Desktop (1440), tablet (820) and phone (390) journeys pass in a real browser with keyboard only, both themes, no console
errors, axe-clean; `make test` and `make ui-check` pass; a receipt re-runs to the same row ids.
