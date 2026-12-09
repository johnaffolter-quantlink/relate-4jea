# Roadmap

Ranked by expected score gain on the rubric (Relate and connected context 30, Functionality 25, Usefulness 20, Creativity 10, Docs and reproducibility 15). Done items are listed so QA can diff before and after.

## Done in this round
- Question box on Overview: intent graph routes a question, the answer is composed from query templates and UI parts, with a Why this view note.
- One type scale (5 sizes), one heading face, 3 weights, spacing on the 4 px grid, controls 32 or 36 px; `tools/ui_audit.js` enforces it.
- Guides for law, finance, health and agents; every cell runs on WASM and on the CLI and is checked (`tools/guides_check.js`, `tools/guides.py check`).
- Reliance receipts and gate, receipt card, answer trace (`sovctx_trace`), CLI verbs `ask`, `add-data`, `selfmap`.
- `make check` and a CI job for build, UX check, audit and guides.
- Full tests on Linux and macOS, nonempty guide checks, source navigation and missing-citation checks on the real page; page screenshots in CI artifacts. Nightly no-key regression keeps scorecards.
- Question answers open source nodes through the shared component catalog. Full citation aliases preserve Code identity; a partial or absent citation asks back.
- macOS code mode keeps CPU and wall limits and monitors resident memory; monitor failure stops the child. The memory bound is sampled, not a kernel address-space limit.

## Next, in order
| # | Item | Rubric lines | Why |
|---|------|--------------|-----|
| 1 | Merge Ask and Query lab entry points behind the question box | Usefulness, Creativity | One front door; the lab stays for people who want to write Cypher. |
| 2 | Render the answer trace in the page | Relate and connected context, Creativity | Shows each gate, query and receipt, which is the connected-context story. |
| 3 | Render page-slot files (law, finance, health) as pages | Functionality, Usefulness | 1,200 pages exist as data but the page does not show them. |
| 4 | Footnote popovers (superscript, per section) | Docs | Cleaner than inline explanations. |
| 5 | Fetchable packs: FDA recalls, Exhibit 21, oa2graph (`make fetch-packs`) | Relate and connected context | 14.7k concept edges are skipped without them. |
| 6 | Blind question set for route probabilities | Functionality | Current fit is on tuned questions. |
| 7 | README Mode section from the store-layout guide | Docs | One .rl file, `relate clone`, `relate info`. |

## Not planned
Anything that gives advice on a user's own situation; the tool shows what changed in public law and data.
