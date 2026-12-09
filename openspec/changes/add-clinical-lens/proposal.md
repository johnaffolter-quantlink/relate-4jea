# Change: add a clinical reasoning lens

## Why
The health pack shows which order sets rest on retracted evidence. A clinician also needs the other half: given one patient's record, which conclusions hold now, why, and what changes them. Same shape as the rest of the repo (a conclusion rests on support; support changes), applied to lab results instead of statutes.

## What changes
- `clinical/`: a self-contained package on Relate. Records become base facts; stratified rules (classify, synthesize, policy, care model) derive conclusions, each with a proof object that is re-checked independently and hash-chained into a ledger.
- Proofs and decision-point partitions (exhaustive, exclusive) export to Lean 4; the kernel checks them, and a forged proof is rejected.
- Synthetic cohort: four invented patients, 16 quarterly reports, monthly home blood pressure, medication events.
- Explorer (`clinical/examples/site`) in the sovctx tokens; runs the same Python in the tab through Pyodide, so what-if values re-reason live and the ledger head must equal the build.
- Gates: tests and ruff in CI; `examples/check_ui.py` runs axe on 6 tabs at 390, 820 and 1440 px in both themes; every Cypher statement passes `tools/cypher_lint.py --strict`.

## Out of scope
Real patient data, clinical advice, validated thresholds (rules are marked DEMO), merging into `store/sovctx.rl` or the shared ontology.
