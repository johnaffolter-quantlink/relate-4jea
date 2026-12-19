# Clinical lens (`localguide` package): local-only guidance over your own records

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

## Systems, sealed predictions and real data

**Reports at four grains.** Each lab report has six panels with accession number, collected, received and reported times, specimen, fasting status, method notes, H/L and critical flags, and comments. Creatinine and eGFR agree through CKD-EPI 2021. UACR is computed from urine albumin and creatinine, and LDL comes from the lipid panel (Friedewald). Home blood pressure is two readings a day on three days each month, with pulse. The explorer shows a whole report, one panel over time, every result, or the raw readings.

**Systems.** `examples/systems.py` adds methylation (homocysteine, B12, folate, MMA, MTHFR genotype), vitamins and minerals, insulin (fasting insulin, HOMA-IR), liver, inflammation, the HPA, HPT and HPTA axes, a dopaminergic marker (prolactin), mood (PHQ-9, GAD-7), sleep, activity, and diet (3-day food records). Biophysical measures are kept apart from biochemistry: HRV, resting heart rate, pulse wave velocity, bioimpedance phase angle, grip and blood pressure. `packs/health.yaml` tags every measure with a system and a kind. It also holds 72 mechanism edges (acyclic, each with its mechanism and kind) and 8 interactions: drug-nutrient, drug-drug, gene-nutrient and diet-drug. Rules v0.3.0 add 14 screens, all DEMO thresholds.

**Point-in-time trials.** `localguide/forecast.py` runs four deterministic agents: persistence, trend, regime-aware mechanistic, and ensemble. Each predicts the next result from records dated on or before a cutoff. Each prediction is sealed with sha256 over canonical text plus a nonce, then chained, before any outcome is read. Code scores the error and coverage, and split-conformal calibration aligns the intervals using only earlier cutoffs. The three arms are open, blind (values only; the checker sees agent codes) and double-blind (also a secret date shift and a subject code; the code book opens after the score seal). The tests check:
- no input is dated after its cutoff
- every one of the 5,856 published seals re-verifies
- blinding hides events
- seeing events helps only the agent that uses them
- aligned coverage lands near 80%

**Real de-identified data.** `examples/nhanes.py` reads NHANES 2017–2018 (CDC/NCHS, public domain) from the `.xpt` files, which are about 22 MB from wwwn.cdc.gov, free, and take about 30 s. It builds survey-weighted percentiles by sex and age band, Spearman correlations across 41 measures, and 240 sampled adults as single-visit records the same rules run on. SEQN is replaced with a random code, age is kept as a 10-year band, and no race, income, geography or dates are kept. Some measures were not available for this cycle: B12, MMA, homocysteine, testosterone, PTH, cortisol, HRV and pulse wave velocity.

**Nothing runs by itself, and every run is priced first.** The live engine starts only on a click. Before it starts, the page shows the predicted download (5.8 MB compressed, 13.9 MB unpacked), the predicted time at the browser's reported speed, and $0. Afterwards it shows the actual figures. Re-running all trials in the browser works the same way. It then checks that the prediction chain head and score seal match the build. A model agent can be priced from your own rates or local speed before one is added.

**Checks.**
- `examples/check_ui.py` runs axe on 9 sections at 390, 820 and 1440 px in light and dark.
- It fails on horizontal scroll, if the engine starts without a click, if the live ledger head differs from the build, or if the in-browser trial re-run does not reproduce the build.
- Every Cypher statement passes `tools/cypher_lint.py --strict`.

## Plasma-cell disorders (myeloma module)

- **Rules** (`localguide/ontology/rules_myeloma.yaml`, generated by `gen_myeloma.py`): IMWG 2014 diagnosis with anemia
  counted only once attributed, 2/20/20 and Mayo MGUS risk, ISS, R-ISS, R2-ISS, IMS-IMWG 2025 high risk, IMWG 2016
  response beside the unpublished 2026 draft. Every decision group is checked exhaustive and exclusive; groups of 14
  rules or fewer are also proved in Lean.
- **Evidence** (`packs/myeloma.yaml`) is context, never a rule: population, comparison, outcome, follow-up, sponsor,
  nuances and a population-match check. Every number shown must appear in `packs/claims/myeloma.yaml` with a source
  and a check date, or `tests/test_myeloma_research.py` fails.
- **Research layers** (`localguide/research/`): harvest from OpenAlex and ClinicalTrials.gov (`harvest.py`), the
  research graph and sealed hypothesis tests (`analyze.py`, `graph.py`), then tagging, grading, efficacy extraction,
  entity alignment, themes and multi-hop insights (`review.py`).
- **Real data**: Mayo MGUS from the R `survival` package (`examples/validate_mgus.py`) and MMRF CoMMpass open-access
  clinical data from the NCI Genomic Data Commons (`research/commpass.py`): unit conversion, cleaning log, the engine's
  ISS rule against the recorded stage, survival by stage, and how many real patients common trial limits exclude.
  Raw downloads stay outside the repo; only aggregates are committed.
- Extra libraries for the research layers: `pip install -e ".[research]"`. Not medical advice; not clinically reviewed.
