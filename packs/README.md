# Data packs (optional, loaded on demand)
Real public data in a small, uniform shape: `nodes.jsonl`, `edges.jsonl`, `pack.json` (claim, sources, licenses, caveats, one demo query). Each pack fits the same `RESTS_ON` / changed-support pattern, so the reasoner, forecast and page queries work on it unchanged. They are not in the committed store: Relate's applied graph type pins relationship endpoint labels and cannot be relaxed, so packs with new labels load into a fresh build.

```bash
python3 tools/load_all_packs.py --out /tmp/union.rl    # about 30 s: build, load every pack, run every demo query
sovctx --db /tmp/union.rl --mode table at-risk --domain law
```
Single pack onto a copy of the committed store (works when its labels already exist, as with `health-retractions`): `sovctx pack packs/<name> --apply`.

| Pack | Nodes | Edges | What rests on what | License of the source |
|---|---|---|---|---|
| meta-model | 192 | 233 | schema-as-graph: classes, relationship domain/range, licenses and packs as queryable nodes | project-original, MIT |
| health-retractions | 274 | 240 | 234 citing articles on 40 retracted papers (retraction notice dates) | OpenAlex CC0; Crossref metadata |
| finance-cfr-events | 481 | 280 (103 not loaded) | dated amendments to 26 CFR 31.3401-3406; 2016-12-30 events are a baseline, never flagged | US government public domain |
| finance-sec-nonreliance | 2,405 | 3,092 | XBRL facts resting on filings the issuer later declared non-reliable (8-K Item 4.02, 2024) | SEC EDGAR public record, facts only |
| finance-holders-13f | 20,096 | 62,186 | 13F positions resting on reports their managers later restated (71 13F-HR/A RESTATEMENTs: 2,517 positions changed or dropped, 5,678 held); 4,041 board and officer seats on 130 large issuers; managers share `sec:cik` ids with finance-affiliates' 13D/13G filers. Built from a knowable store (`tools/knowable_pack.py`) | SEC EDGAR public record, facts only |
| finance-finqa-stale | 99 | 422 | 57 FinQA benchmark questions cut from 10-Ks later declared non-reliable, where the restated statements match | FinQA MIT; hammerlabs labels CC-BY-4.0; EDGAR |
| law-forms-intent | 2,015 | 2,412 | 214 official CA, TX and CO court forms resting on the 480 statutes printed on them; stale when a statute changed after the form's revision | State government public record; statutes are public-domain edicts |
| law-forms-gapfill | 133 | 356 | dates for undated TX and CO forms, with the evidence behind each date | same |
| health-clinvar-nutrigen | 7,561 | 13,241 | papers and variants resting on ClinVar classifications later changed (event dates are snapshot windows, flagged `certain` or not); SNP, submitter and CPIC guidance nodes; gene to nutrient links as cited associations | ClinVar, dbSNP public domain; ClinGen CC0; ChEBI CC BY 4.0 |

Union totals and pack counts: see [`docs/MAP.md`](../docs/MAP.md) (`make packs` prints them).

## Attribution
- ChEBI (CC BY 4.0), EMBL-EBI, https://www.ebi.ac.uk/chebi/: nutrient and nutrient-form nodes in health-clinvar-nutrigen.
- hammerlabs/sec-restatement-8k-402 (CC BY 4.0), Hugging Face: labels used to cross-check finance-sec-nonreliance and select finance-finqa-stale.
- UniProt (CC BY 4.0), https://www.uniprot.org/ and QuickGO (CC BY 4.0), https://www.ebi.ac.uk/QuickGO/: gene function and GO annotations in health-clinvar-nutrigen.
- GWAS Catalog, EMBL-EBI terms of use, https://www.ebi.ac.uk/gwas/: SNP to trait associations in health-clinvar-nutrigen.
- CPIC (cpicpgx.org): guideline and publication identifiers only; titles and dates come from OpenAlex (CC0).
- Rhea (CC BY 4.0), SIB, https://www.rhea-db.org/: catalytic activities behind gene-to-nutrient links.
- FinQA, Chen et al. 2021 (MIT), notice in [THIRD-PARTY.md](THIRD-PARTY.md). ClinVar and dbSNP: NCBI. OpenAlex and Crossref: metadata facts, CC0.
- Gene to nutrient links are cited associations from UniProt, Rhea and ChEBI, not health advice. Citation is weak evidence of reliance. Flags mean "check this", not "this is wrong". Not legal, financial or medical advice.
- Removed from this copy: the issue taxonomy and its `SERVED_BY` edges (project-original, not shipped), a law pack whose license is share-alike, and a pack whose source terms are unconfirmed.
