# localguide

Local-only guidance over your own records. Uses MedGemma 2 for health, Gemma 4 for other domains, EmbeddingGemma 2 for search, and [Relate by Neo4j](https://relatedb.ai) as an embedded graph database: one `.rl` file, queried in Cypher, with vector search built in. Nothing leaves the machine. See [ARCHITECTURE.md](ARCHITECTURE.md).

## Try it without models

```bash
pip install pyyaml relate-db==1.6.0 pytest
PYTHONPATH=. pytest
L="python -m localguide.cli --db demo.rl --offline-test"
$L add-concern --subject me t2d ckd htn
$L ingest --subject me --domain health tests/fixtures/labs_2025-09.txt tests/fixtures/labs_2026-03.txt tests/fixtures/bp.csv
$L ask --subject me "How are my kidney numbers trending?"
```

## With real local models

1. Download EmbeddingGemma 2 weights once and point `--embedder-path` at that folder (`pip install sentence-transformers`).
2. Serve MedGemma 2 and Gemma 4 locally with Ollama on `127.0.0.1:11434`. Set `LOCALGUIDE_MODEL_HEALTH` and `LOCALGUIDE_MODEL_FINANCE` (and so on) to your local tags.
3. Drop `--offline-test`.

## Causal and decision tools

```bash
L="python -m localguide.cli --db demo.rl"
$L event --subject me --domain health --factor ace_arb "Started lisinopril" 2025-07-01
$L causal sbp egfr                    # confounders, mediators, adjustment sets, signed paths
$L effect --subject me 1 sbp          # n-of-1 before/after with rival explanations
$L decide --subject me decision.yaml  # EV, EVPI, regret, sensitivity
$L agent --subject me "Did starting lisinopril change my blood pressure?"   # tool-calling agent (needs Ollama)
```

## Knowledge base and proof-checked reasoning

```bash
L="python -m localguide.cli --db demo.rl"
$L kb-load --author dr_a content/demo_kb.yaml
$L kb-review cpm ckd_stage in_review --by dr_a && $L kb-review cpm ckd_stage approved --by dr_b
$L kb-ask "How is chronic kidney disease staged?"
$L cpm --subject me ckd_stage            # run the care model on your records (--mermaid to export)
$L alerts --subject me                   # board-owned critical-result rules
$L reason --subject me --cpm ckd_stage   # layered conclusions, checked proofs, Lean 4 file in proofs/
$L ontology --lean Upper.lean            # validate the graph against the upper ontology
lean proofs/decision_me.lean             # kernel-check the proofs (needs Lean 4)
```

## See a traced run

```bash
python examples/demo.py                  # runs everything under the tracer, writes examples/site/data.json
cd examples/site && python -m http.server 8000   # open http://localhost:8000
```

## Add a domain

Copy `localguide/packs/career.yaml`, then edit its measures, concerns, factors, causal edges, model, prompt, red flags and keywords. No schema change is needed.

## Live explorer (examples/site)

`python3 examples/build_site.py` runs the full traced platform on the synthetic cohort (`examples/cohort.py`: 4 patients, 16 quarterly lab reports 2023–2026, monthly home BP, medication events), snapshots every patient at every report date, compiles each latest snapshot's proofs with Lean 4 (plus a tamper test that must be rejected), runs the test suite, and writes `examples/site/data/*.json`.

`examples/site/index.html` loads that data and the engine's own Python (`data/py.json`: `live.py`, `reasoning.py`, `trace.py`) into Pyodide 0.27.7, so every as-of date and every what-if value is re-reasoned in the browser. With no overrides, the live ledger head must equal the build's (shown as "identical to the build"). Add `?pyodide=<url>/` to serve Pyodide locally.

Tabs: Summary (Decision Cards, change summary, results), Reasoning (layers 0–4, what-if inputs, live diff), Timeline (results, medication starts, card swimlanes, as-of cursor), Trace (this run, or the platform run on Relate with the agent trail), Sources (records with used lines, knowledge articles, every rule's sentence), Proofs (Lean status, tamper result, partitions, hash-chained ledger, Lean file).
