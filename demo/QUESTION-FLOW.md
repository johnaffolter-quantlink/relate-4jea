# One question workspace

Baseline: public `a2db2ef`. The [visual comparison](QUESTION-FLOW.html) uses actual, unretouched page captures at 1440 and 320 px. Trace is a new view, so it has no before image.

## What changed

- One Ask entry opens Question first. Templates, Query and Trace are its secondary modes. All existing answer, template, lab and lens hashes remain usable.
- Source navigation retains the question, answer execution and query inputs. Templates retain fields and results across mode changes. Edits clear obsolete results.
- A query opened from an answer carries its actual statement and parameters. Edited queries, rejected writes and parse failures produce distinct traces. An input-validation failure does not pretend a query ran.
- The trace page reuses the public Text, Table, Kpis, Badge, Callout and NodeRef renderers. Tables keep short headers and statuses together; details hold advanced query/JSON information.
- Browser execution records are distinct from full native checks. `GET /api/trace?question=...` calls the existing `answer_trace.build` on a read-only connection. It accepts only a question of 1 to 2000 characters and does not expose saving, draft or receipt inputs.
- Native checks are a separate backend plan for that question; they do not validate an edited browser query. Recorded examples are labeled recorded. HTTP template results retain their transport and a credential/query-stripped endpoint; their identifiers are not resolved against a potentially different browser graph.
- Phone navigation uses a labeled disclosure menu and an Explore picker. The header stays available while scrolling, and the tour follows the consolidated flow. Keyboard navigation, Escape and focus return are exercised.

## Validation and limits

- Core suite: 423 passed, 2 skipped on macOS. The optional Python UI probe and absent harvest helper remain skipped; separate real-browser checks run.
- Seven native HTTP tests cover real gates, immutable store bytes, enforced read-only connections, invalid/oversized/extra inputs, identity, advice and origin refusal.
- Browser flow checks cover two themes at 1440, 768, 390 and 320 px: questions, sources, exported JSON, edited/failed queries, templates, field persistence and transport labels. The HTTP Query API response is mocked for its transport contract; the local native backend is real.
- The real backend response is delayed during a Question/Trace round trip to check visible state against the exported result. The committed store hash remains unchanged. The eight-step tour is exercised at phone and desktop sizes.
- All 12 templates, tool payloads and Python examples run through the existing check. One generated Python example executes read-only.
- Layout audit: 20 offline views, seven widths from 320 to 1920 px, two themes (280 states), including a populated trace. Accessibility: 42 scoped states, zero automated WCAG violations in the local run. Neither check claims every possible interaction.
- Ruff, strict Cypher checks, guides and plugin contracts are included in the release gates. See the exact revision’s [Actions](https://github.com/johnaffolter-quantlink/relate-4jea/actions) for final CI.
- No cloud deployment or new model call. Historical benchmark model trajectories remain recorded runs. Video approval and Devpost submission remain the author’s steps.

Editable source: `explorer/wasm_template.html`, `explorer/door.js`, `explorer/question.js`, `ontology/ui-catalog.json`, `src/sovctx/serve.py`. Remaining page-slot, footnote and pack work is in [the roadmap](../docs/ROADMAP.md).
