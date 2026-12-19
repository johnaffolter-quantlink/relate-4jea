# Spacing and UX laws pass

## Why
The 2026-12-19 audit and screenshots of Canvas found the shell passes its numeric limits but breaks basic layout laws:
the disclaimer overlaps the canvas edge, the floating toolbar sits on the canvas border, six controls are greyed out at once,
mobile shows two "Canvas" navigation controls, the tool rail is cut off with no cue, and the "Start here" card covers the graph.

## What
One CSS pass on `explorer/wasm_template.html` (and the regenerated `standalone.html`), no behaviour change beyond hiding what cannot act.

## Laws applied
- Proximity and one scale: every gap and padding is a step of `--s1..--s7` (4, 8, 12, 16, 24, 32, 48). No 2, 3, 5, 6 or 14px.
- Fitts: tap targets at least 32px high (44px on touch); toolbars never touch an edge.
- Hick: controls that cannot act right now are hidden, not greyed (Freeze, Group, Ungroup, Format, Stop, Align).
- Jakob: one navigation control per view; the same control looks and sits the same everywhere.
- Common region and no overlap: overlays (disclaimer, toolbar, hint card) never cover content they are not about.
- Visible affordance: a scrolling rail shows that it scrolls; a dismissible card has a close button.

## Acceptance
- `node tools/ui_audit.js` passes with off-grid share at or below 1.0% (now 1.6%) and no new font size.
- Canvas screenshots at 1440 and 390 show no overlap between the disclaimer, rail, toolbar and hint card.
- `make test` and `make lint` pass.

## Ontology ids
None. Presentation only; no `ui-catalog.json` component id changes.

## Cost
CSS only, under 60 lines net.
