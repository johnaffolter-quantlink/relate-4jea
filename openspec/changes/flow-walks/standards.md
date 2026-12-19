# Ideas, consistencies and standards alignment

Spec: `openspec/changes/flow-walks/proposal.md`. Ideas only; none is built until you pick it. Each row names what we have today and the standard it would map to.

## A. Map what we already have onto a standard (cheap, mostly export-side)
| We have | Align to | What it buys |
|---|---|---|
| Schedule rules (`every`, `at`, zone) | iCalendar RRULE (RFC 5545) and IANA zones, times in ISO 8601 | Export a schedule to any calendar; a test that our next-run times equal an RRULE library's |
| Forecast cards: licence, citation, hash | W3C PROV-O (`prov:wasDerivedFrom`, `prov:wasGeneratedBy`) and DCAT dataset records; SPDX licence ids | A forecast is traceable to its dataset and method in the one graph |
| Call tracing (agent, run, purpose, parent, span) | OpenTelemetry GenAI semantic conventions (span, attributes for model, tokens) | Our cost log opens in any trace viewer without a converter |
| Labels in `ui-bindings.json` | SKOS `prefLabel` / `altLabel` plus BCP 47 language tags | A second language is rows, not code |
| Datasets list | Frictionless Data package or Croissant metadata | Training data and public series share one described format |
| Forecast scoring (interval score, coverage) | Proper scoring rules (pinball loss, CRPS) named in the record | Scores comparable with published ones |
| Panels and dialogs | WCAG 2.2 AA (focus not obscured, target size 24 px, dragging has a non-drag option) and the ARIA dialog pattern | A checklist the audit can fail on |
| Flow records (before, after, change) | W3C Web Annotation or JSON-LD with `prov:` terms | Records join the graph, not a side file |

## B. Consistency fixes inside the app
1. One panel shell: `SOV.panel` now serves Forecasts; move the Schedule dialog onto it so head, close, focus trap and scroll lock live in one place.
2. One chart style: forecast SVG and the canvas share colours and line weights through tokens only.
3. One empty, error and loading sentence set, all from labels (`none`, `offline`, `cap`), shown the same way in every panel.
4. One keyboard map: Escape closes, Tab traps, `/` opens the palette, arrow keys move in lists; list it once in labels and test it.
5. Drag has a keyboard twin everywhere (drag a node to the clock has "Schedule this" in the palette; keep that rule for every new drag).
6. Spacing tidy: the `cv-btn` 5 px padding and `dl.kv` 14 px margins are most of the 1.1% off-grid.
7. One date format: ISO in data, a plain phrase in the UI, produced by one helper.

## C. New ideas that fit the standing rules
1. **Forecast leaderboard from our own log**: each forecast is hashed and later resolved, so rank methods by interval score per dataset, in the page. Local only.
2. **"Why did this change" view**: a flow-walk diff next to the graph's evidence for the same item.
3. **Schedule + forecast link**: a schedule that checks a dataset and says when the new value fell outside its band (the surprise is the news).
4. **Label coverage gate**: a test that every `T('key')` has a label and no label is unused.
5. **Walk records as eval cases**: the same flow file is the UI regression check, a training example, and an agent task with a pass/fail.
6. **Budget view**: `sovctx costs` as a small panel (per agent, per run), reading the same log.
7. **Provenance chip** on any number: click shows dataset, licence, method, hash (the forecast card's "How this is made", reused).
8. **Contrast and motion audit** in `ui_audit`: fail on contrast below 4.5:1 and on any animation not gated by reduced-motion.

## D. Suggested order (smallest steps that remove the most risk)
1. B1, B3, C4 (consistency, no new surface).
2. WCAG checklist in the audit (A, C8), then axe on both panels.
3. PROV-O and OTel field names on records we already write (no new data).
4. The flow-walk runner, then C5.
Items touching the ontology need a `Flow`/`ForecastRun` class and a SHACL shape in the same PR (standing rule).
