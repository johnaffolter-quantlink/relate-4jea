# The same check, other examples

The product is built for one job: a lawyer, or their research agent, checking whether the decisions they cite rest on statutes amended since (see the [README](../README.md)). The relationship that does the work, `(dependent)-[:RESTS_ON]->(support)` plus a dated change on the support, is not specific to law. These lenses run the same rules (`src/sovctx/reason.py`) on other kinds of reliance. They are optional; none is needed for the law flow.

## Use cases
One relationship does the work, `(dependent)-[:RESTS_ON]->(support)`, so law, finance and health share every query. See [`USE-CASES.md`](../USE-CASES.md).
- **Law (primary):** which decisions rest on a statute amended after they were decided? 220 of 654 (34%) are flagged; the case data has no amendment signal for California.
- **Finance:** which tax rules rest on which statute? Six rules, one flagged (C.R.S. § 39-26-105). Not tax advice.
- **Health (synthetic):** which order sets rest on a recommendation that rests on a retracted study? Invented guidelines, no patient data.
- **Clinical reasoning (`clinical/`):** the health lens at the point of care.
  - **Rules and proofs:** layered rules over one patient's record cover kidney risk (KDIGO), potassium on an ACE inhibitor or ARB, blood pressure and lipids. They also cover methylation, vitamins, insulin, the HPA, HPT and HPTA axes, prolactin, mood, diet and biophysics (HRV, arterial stiffness). Every conclusion carries a proof that is re-checked, hash-chained and compiled by Lean 4.
  - **Predictions:** agents make sealed point-in-time predictions under open, blind and double-blind arms, then are checked and calibrated.
  - **Real data:** NHANES 2017–2018 (CDC/NCHS, public domain). The reference population is the 5,265 adults in that cycle's exam data, used for survey-weighted percentiles; the same rules then run on a sample of 240 of them as de-identified single-visit records (`clinical/examples/nhanes.py`).
  - **Explorer:** runs the same Python in the tab, and only after it shows the predicted download, time and cost.
  - See [`clinical/README.md`](../clinical/README.md). Four invented patients plus public survey data. Not medical advice, diagnosis or treatment.
- **Proofs and specs:** which paper claims break if this lemma changes?
## One theme, four lenses
Theme: **what has lost its footing?** One pattern, `(dependent)-[:RESTS_ON]->(support)`, plus a dated change on the support. Each lens stands alone, and they link in one store through the shared model.
```
                  (dependent) -[:RESTS_ON]-> (support) <-[:AMENDS]- (dated change)
   Law                  Finance                  Health                    Agents and code
   decisions, forms     tax rules, filings       papers, variants          claims, work leases
   -> statutes          -> statutes, 8-Ks        -> retractions, ClinVar   -> proofs, forks, verdicts
   \__________________ one store, one upper model, cross-domain links ___________________/
```
Linked end to end: a Texas tax statute carries law decisions and a finance rule at once, so one amendment flags both.
```cypher
MATCH (a)-[:RESTS_ON]->(s:Statute)<-[:RESTS_ON]-(b)
WHERE a.domain = 'law' AND b.domain = 'finance'
RETURN s.id AS statute, count(DISTINCT a) AS law_decisions, count(DISTINCT b) AS finance_rules
ORDER BY law_decisions DESC LIMIT 3   // Tex. Tax Code § 151.051: 10 decisions, 1 rule
```
**Agents use the same graph.** They read and write it through MCP; it is their shared working memory. Measured with scripted agents (no model), each step useful alone and chainable:

| step | what the graph does for agents | measured |
|---|---|---|
| plan | leases and `plan` keep agents off each other's nodes | duplicate root causes 10.85 of 24, down to 0 by construction (a lease refuses a second claim), at 43.9 claim calls (`bench/COORD.md`) |
| act | code mode: one short program over a read-only API instead of many tool calls | 73 calls to 14, input tokens down 72%, same answers (`harness/README.md`; measured before a tool rename, see `docs/MEASURED.md`) |
| remember | saved queries and findings, reused by intent; publish under leases | agent B: 0 duplicate findings (vs 3), 3 new statutes covered, 0 program tokens written (`make demo-agents`) |

Finance is the independent proof. The 2024 SEC non-reliance pack (8-K Item 4.02, facts resting on filings the issuer later declared unreliable) scored precision 0.85 and recall 0.73 against separate labels (hammerlabs, CC BY 4.0), at filing level (reported by the author; the labeling script is not in this repo, so not reproducible here, see docs/MEASURED.md); the disagreements were not adjudicated.

A second finance pack, `finance-holders-13f` (built from the public SEC Form 13F and Insider Transactions data sets; sources in [pack.json](../packs/finance-holders-13f/pack.json); rebuild from sec.gov with `tools/sec_holders_store.py`, which reproduces the committed pack exactly), applies the same pattern to fund holdings: each position `RESTS_ON` its 13F report, and a later 13F-HR/A RESTATEMENT `OUTDATES` it. In 71 restated reports, 2,517 of 8,195 positions changed after filing; one listed 7.0 billion NVIDIA shares that the restatement put at 35.0 million (the shares column held dollars). Checked against the 13D/13G pack: 75 of 76 stakes in the window also appear in the 13F.

## Data packs
Twenty-one packs of public data (retracted papers, SEC non-reliance notices, CFR amendments, court forms, ClinVar reclassifications, geo and shared concepts) share the `RESTS_ON` shape. They load into a separate fresh build, not the committed store, because Relate's applied graph type pins endpoint labels. The offline page holds the committed store; `make app-union` serves the combined build.
```bash
make app-union      # builds /tmp/sovctx-union.rl (about 1 minute), then serves the page and chat over it
```
Counts, licenses and attribution: [`packs/README.md`](../packs/README.md).
