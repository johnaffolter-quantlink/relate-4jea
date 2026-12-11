---
name: sovctx
version: 0.3.0
description: Query and update the sovctx provenance graph (law, finance, health, proofs) before trusting or changing anything. Use when asked what rests on a statute, study or filing, whether a flag is stale, who decided what and when, or to find a decision by meaning. Pairs with the relate skill (`relate skill install`) for engine questions.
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
- Provenance and recall (same names in CLI, MCP and chat; see `cookbookapi.VERBS`): `review <id> <verdict> "<reason>"` and `remember <id> "<text>"` write and record the call that wrote them; `calls` lists this session's newest calls (failed ones show as rolled_back); `lineage <id>` names the call and the question that wrote a node and the reads since; `believed <id> <YYYY-MM-DD>` shows what the review log believed on that date and what it learned later; `decisions "<words>"` finds court decisions by meaning and words together with the amendment after each; `resolve "<citation>"` returns scored typo-tolerant candidates (`fuzzy`, band match or review) when the rules find nothing. Never merge a `review` band automatically.
- Ask over the graph: `ask "<question>"` anchors on statute citations (any spelling) and rare words, lets structural words (amended, superseded, rests on) pick a bounded hop, and returns only path evidence with ids to cite; no model is called.
- Self-map: `selfmap [--question "<where/who uses/is it tested>"]` maps this repository (modules, tests, docs, specs, tools, packs, pages) and returns the next fixes ranked by what depends on them; run it before choosing what to work on, and run `make selfmap` for the same list in a terminal.
- Look back at your own steps: `steps` (last `n`, next page with `skip`, or everything after `since_iso`), `budget` (calls and tokens per session), `recent` (newest calls across sessions, stable order), `call_audit` (with `id`: who wrote a node and which reads returned it since; without: failed calls with errors and per-tool cost).

Rules (aligned with the relate skill, which governs the engine):
1. Run `sovctx schema` first, then `agenda` before acting on flags; the graph is the shared memory.
2. Values go in arguments, never into Cypher text. `cypher` is read-only; give it a `LIMIT`.
3. A capped result is not complete: check `truncated` before treating rows as the whole answer.
4. Do not retry a failed call blindly: a repeated (session, seq) is refused on purpose. Fix the cause and read the `hint`.
5. Work in your own fork (`SOVCTX_AGENT=<name>`); the committed store is never written. `delta` and `merge` carry decisions back.
6. For the raw engine, `relate serve --mcp stdio --read-only --safe --database store/sovctx.rl` exposes `get_schema` and `read_cypher`; install its skill with `relate skill install`.
