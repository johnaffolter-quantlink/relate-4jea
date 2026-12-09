# Release refinement

Before: public revision `5112137`. After: the source in this checkout. The four
lenses, intent graph, guides and answer-trace backend were already present; this
round improves their presentation, navigation and reliability.

Open [the visual comparison](RELEASE-REVIEW.html) to switch between Overview,
Templates and Review at desktop and phone sizes. Images are actual page captures,
with no mock data or image retouching. Editable UI source:
[`explorer/wasm_template.html`](../explorer/wasm_template.html),
[`explorer/door.js`](../explorer/door.js) and the existing
[`ontology/ui-catalog.json`](../ontology/ui-catalog.json).

## What changed

| Area | Before | After |
|---|---|---|
| Navigation | Icon rail; some hash changes did not render the requested lens | Visible labels, active tabs kept onscreen, keyboard navigation and working lens links |
| Overview | Counts before the question; repeated source lines; prominent warning styling | Question first, grouped provenance, clearer hierarchy and quiet, visible information notes |
| Templates | Loose control rows, raw slot names and an exposed code area | Controls beside the editor on desktop, stacked on phones; labels from the canonical template catalog; secondary connection options |
| Sources | Results were mostly plain table text | Existing NodeRef components open readable source names; keys remain intact |
| Citation identity | A number could substitute a different Code | Full normalized aliases; absent or ambiguous citations ask back |
| Query controls | Hidden editor after opening; collapsed source search fields; fractional row limits reached the engine | Editor opens; fields retain their shared 36 px height; integer limits are checked before running; Python examples are valid and read-only |
| Error and first-visit states | Weak dark error contrast; focus could leave the notice | Error tokens work in both themes; first-visit focus stays inside its existing dialog |
| Code mode | macOS programs failed before starting | CPU/wall limits retained; sampled resident-memory guard stops oversized programs or a failed monitor |
| Automation | Subset tests; no nightly workflow in the public repo | Full Linux/macOS tests, screenshots, question/template checks, scoped accessibility and nightly no-key regression scorecards |

## Checks and their limits

- Local core suite and a fresh checkout with a new environment: 416 passed, 2 skipped. The absent harvest helper and the
  optional Python browser probe are skipped; separate real-browser checks run.
- Clinical suite: 96 passed, 1 skipped because embedding weights are absent.
- Ruff and strict Cypher checks passed. The Cypher report distinguishes dynamic
  statements and allowlisted notes; those are not invented execution passes.
- Ten question cases in both themes at 1280, 390 and 320 px, including missing
  citations, source navigation, keyboard navigation and opening the Law editor.
- All 12 templates run at 1280 and 320 px. Tool-call payloads parse, Python
  examples parse, one Python example executes read-only, and fractional limits
  are refused. This does not check a remote HTTP/MCP connection or OS clipboard.
- Layout audit: 19 views, six widths, two themes. It checks view identity,
  clipping, field heights, active navigation, errors and typography constraints. This is not a
  test of every interactive state. CI keeps the screenshots for inspection.
- Accessibility: 28 reading/query/error states, with zero automated WCAG
  violations in the local run. Automated checks do not replace keyboard use or
  visual review.
- The no-key regression suites reported no regressions against the committed
  baseline. Model trajectories are recorded runs; no new model was called.
- All 21 data packs loaded in a fresh native Relate build: 41,686 nodes and
  75,863 edges. All 20 declared demo queries returned rows; one pack has no demo
  query. Skipped edges remain explicit in the loader output. The committed store
  still has 3,023 nodes and 6,344 edges; its full-text and vector indexes exist.
- The handoff's private `canonical_check.py` and original `fresh_run.sh` were
  unavailable in the public tree. Their historical 12/12 and 18/18 results are
  not claimed as new checks here.
- An independent agent reviewed code and actual browser controls. Its reported
  routing, focus, contrast and integer-validation issues were addressed.

See [Actions](https://github.com/johnaffolter-quantlink/relate-4jea/actions) for the
exact revision's CI result. A passing subset is not a deployed end-to-end test.
No cloud deployment was performed.

## Next work

1. Connect the existing answer-trace backend to a page view.
2. Render the existing page-slot files with the shared catalog.
3. Add section-level source notes where a short note improves the reading flow.
4. Revisit the importer/schema and fetchable-pack patches when their originals
   are available; preserve license exclusions and use the existing importer.
5. Record and review the final video on the published revision. Video approval
   and Devpost submission remain the author's final steps.

No claim here changes the data limits: a law flag is a reliance signal, the
committed health examples are synthetic, and the benchmark is small and authored
for this project. Not legal, investment, tax, accounting or medical advice.
