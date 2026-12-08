# Change: align the graph to law (primary), finance and health

## Why
The entry must make sense to a judge outside our projects. The shared shape is: an assertion rests on support; support changes; what is now stale?
Law: a decision rests on a statute that was later amended. Finance: a tax rate or filing rule rests on a statute. Health: an order set rests on a recommendation that rests on a study.

## What changes
- Domain packs from public or synthetic data only: law (CC0 case law and public statutes), finance (public state sales-tax rules and IRS Pub 15-T), health (SYNTHETIC guideline graph, no patient data).
- One unified `RESTS_ON` relationship and `domain` property so one set of queries serves all packs (rests-on, impact, stale).
- Real local embeddings (bge-small via fastembed, optional) with hashed fallback; backend recorded in the store.
- Relate WASM explorer that runs Cypher against the committed graph in the browser.

## Out of scope
Real patient data, client data, legal advice; clinical claims in the health pack are synthetic placeholders.
