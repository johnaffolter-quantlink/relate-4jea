---
name: sovctx
description: Query the project provenance graph (specs, claims, Lean theorems, datasets) before changing or trusting anything.
---
Run from the repo root with `PYTHONPATH=src python3 -m sovctx.cli <cmd>`; output is one JSON envelope (`columns, rows, truncated`).
- `impact <decl:...>`: what breaks if this theorem/def changes (dependents, claims at risk).
- `proof <claim:...>`: Lean decls, supporting lemmas, axioms behind a claim.
- `stale`: dangling claims, unproved claims with blockers, open tasks, theorems no claim reaches, non-standard axioms.
- `rights`: datasets and whether they may leave the machine.
- `remember <id> "<text>"` / `recall <id>`: write and read agent notes on any node.
- `search "<text>" [--kind claim|requirement|task|change|decl]` / `hybrid "<text>"`: vector search, then proof/support counts by traversal.
- MCP: `python3 -m sovctx.mcp_server` exposes the same as tools.
- `explain <claim:...>`: shortest path claim -> decl -> axiom. `blast`: decls ranked by dependents. `propagate-stale <decl:...>`: mark dependent claims stale in one transaction (write; use a copy).
- `domains`, `at-risk [--domain law|finance|health|assurance]`, `dependents <id>`, `rests-on <id>`: cross-domain RESTS_ON queries (law, finance, synthetic health, proofs). Ids: `statute:Tex. Tax Code § 151.051`, `opinion:cap:6876516`, `orderset:SYNTH-OS-12`.
- `qpp <id> [--hops N]`, `stale-chains [--domain d]`: quantified path pattern reach and stale-through-fresh chains. `timeline <id or any citation spelling>`, `as-of <statute id> <YYYY-MM-DD>`, `events <start> <end>`: dated amendment events and the state of reliance on a date. `nearby <lat> <lon> [--km]`, `geoid <digits>`, `jurisdictions`: Census GEOID hierarchy and point distance. `resolve <citation>`, `align-report`: entity alignment to public authority ids (unaligned is reported, not guessed).
- Reasoning and memory: `agenda [--domain d]` (review queue by strength; start here before acting on flags), `why <id>` (rule, premises, strength, evidence basis, prior verdicts, ontology classes), `review <id> confirmed|dismissed|needs-info "<reason>"` (shared memory across agents; a reason is required), `derive` (counts by rule/basis), `audit` (fact contradictions with repairs), `ontology [term]` (crosswalk to Lex Core, ELI, PROV-O, OWL-Time, GeoSPARQL, schema.org). MCP: `sovctx_agenda`, `sovctx_why`, `sovctx_review`, `sovctx_derive`, `sovctx_audit`, `sovctx_ontology`. Strength: corpus-history flags 1.0, decision-metadata-only 0.6, review-window 0.5, x0.7 per inherited hop. Check `agenda` first; never re-open a settled item without new evidence.
- `python3 tools/improve.py [--apply]`: bounded loop that retunes strengths from the verdicts above; needs 20 labels and a held-out gain of 0.02, logs to improve/ledger.jsonl.
- `cypher "<MATCH ...>"`: read-only; writes need `--write`. Labels add Opinion Statute Authority Event Jurisdiction Rule Computation Source Guideline Recommendation Study OrderSet IcdCode; dates and points are typed (`e.start_d`, `j.loc`).
Errors print `{"error","hint"}` on stderr; follow the hint. Ids: `claim:proofdemo:eq1`, `decl:ProofDemo.total_split`, `proj:example`.
