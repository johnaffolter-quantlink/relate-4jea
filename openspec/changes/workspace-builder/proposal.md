# Workspace builder: pages, layouts, bindings, data sources

Spec: openspec/changes/workspace-builder/ (builds on workspace-journeys: bindings, workspace document, honest labels)

## Goal
A person can lay out several pages of widgets, attach data sources to them by dragging, see every connection, and preview the result, with no code.

## Scope
Canvas > Build, in `explorer/` only. Reuses the catalog components (Text, Kpis, Table, Chart, Callout, RefList, Legend, Control, Badge), `uiRender`, the `{{path|format}}` bindings and the `$state` store from Landscape. No new catalog types, no new dependencies.

## Core requirements
- **Pages.** Add, rename, reorder, delete pages. Sources and state are shared by all pages, so a control on one page can drive a table on another.
- **Layout.** Drag and resize on an 8 px grid with alignment guides to other widgets' edges and centres. Align left/centre/right/top/middle/bottom and distribute for a multi-selection. Keyboard: arrows move (Shift = 8 px), Delete removes, Ctrl+Z/Ctrl+Shift+Z undo and redo.
- **Sources.** A source is a name, a read-only Cypher statement and parameters. It must carry a `LIMIT $lim`. Parameters can bind to state (`{{state.lim}}`). Statements that write are refused. Rows are never stored in the document.
- **Binding by dragging.** Drag a source chip onto a widget: the best property is bound (Table rows, columns and refs; Chart series; Kpis from the first row; Text count; RefList). The inspector shows each property's binding and can change or clear it.
- **Connections drawn.** A line from each source (and each state key) to every widget that reads it, on the page being edited. Selecting a widget or source highlights its lines.
- **States.** A source with no result, an error or an unsupported shape shows an empty or error state with Retry; never a blank box.
- **Preview.** Same pages, no handles, tabs to switch pages, controls live.
- **Document.** One JSON document (`sovctx-builder/0.1`), saved in the browser, exported and imported as a file. Import validates against the catalog and refuses unknown versions.
- **Honest.** A starter template is labelled as an example over this graph.

## Ontology ids
`sovctx-builder/0.1` (document), `sovctx-ui-catalog/0.1` (components, unchanged), `sovctx-landscape-ui/0.1` (binding syntax, unchanged). No `ql:` or `qa:` terms.

## Acceptance checks
`node tools/builder_check.js` (pure: snap, guides, align, distribute, shapes, auto-bind, links, history, read-only guard, import validation) and `--browser` (drag from a source onto a widget binds it, a line appears, preview shows the data, reload keeps the document, 1440 and 390 px, no page errors).

## Cost
About 700 lines in `explorer/builder.js` and `explorer/builder_view.js`. No dependencies. The standalone page grows by that.

## Not done
Real-time collaboration (the document is a plain JSON object, ready for a CRDT map later). Saving the document into the committed store. Pages linked by buttons. Touch-drag on phone (phone gets list editing, not freeform drag).

## Status
Built: Canvas > Build (`explorer/builder.js`, `explorer/builder_view.js`), plugin `view.build` (in the `all` pack), `tools/builder_check.js` (pure and browser, in `make check`). Checked at 1440 and 390 px. Phone editing is a scrolling canvas, not a touch-drag layout; preview stacks widgets in reading order. Not checked: axe, a real touch device, light/dark screenshots of this view.

## Summary strip, filter and linked highlight (built)
Modelled on the Mission Control pattern: one strip counts widgets, sources and connections and how many need attention; one filter (All, Bound, Not bound, Needs attention) fades the widgets it does not pick; hovering or focusing a source, a state key or a widget lights what it is connected to and fades the rest. Status per widget: bound, not bound, empty (a source returned no rows), failed (a source errored). Checked in `tools/builder_check.js`.

## Plain-language setup and refresh (added)

- **Add something**: a gallery of ready-made cards (`Builder.RECIPES`, data rows). One click adds a bounded read-only source and a bound widget; no query text is shown.
- **Keep this up to date**: only when opened, every minute, hour, day or week (`Builder.SCHEDULES`, `isDue`). Stored in the browser beside the document, not in it.
- **What it does not do**: it runs only while the page is open and catches up when reopened. It is not an unattended background job. Landscape and Radar read the same graph, so they have no schedule; they pin to Build with "Add to Build".

## Watch it run (added)

A refresh shows as steps on one line ("2/4 Reading law_changes", then "All steps done"), and **Take over** pauses automatic refresh until **Hand back**. Own design and code; no licensed source is in this public repository.
