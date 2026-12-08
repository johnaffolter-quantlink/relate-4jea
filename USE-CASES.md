# Use cases, aligned (law primary; finance and health variants)
Each row is one question a person or agent asks. The same answer is reachable four ways, over the same Relate graph.

| Use case | Question | Relationships traversed | CLI | MCP tool | Explorer lens (left panel) |
|---|---|---|---|---|---|
| Trust | Is every claim backed by a proof, and what blocks the rest? | Claim -PROVEN_BY-> Decl; Claim.status, blocker | `stale` | `sovctx_stale` | Which claims are not proved? |
| Proof trace | Which theorems and axioms does this claim rest on? | Claim -> Decl -USES*-> Decl -USES_AXIOM-> Axiom | `proof`, `explain` | `sovctx_proof`, `sovctx_explain` | click a claim, "What it rests on" |
| Change impact | If I change this lemma, what breaks? | Decl <-USES*- Decl <-PROVEN_BY- Claim | `impact`, `blast`, `propagate-stale` | `sovctx_impact`, `sovctx_blast` | Which theorems carry the most weight? |
| Planning | What work is still open, per project? | Change -HAS_TASK-> Task (done=false) | `stale` | `sovctx_stale` | What work is still open? |
| Compliance | May this dataset leave the machine? | Project -HAS_DATASET-> Dataset (rights) | `rights` | `sovctx_rights` | Which datasets are blocked? |
| Discovery | Where is the node about X? | vector index over Claim, Requirement, Task, Change, Decl, then traversal | `search`, `hybrid` | `sovctx_search`, `sovctx_hybrid` | search box |
| Agent memory | What did an earlier agent learn here? | Note -NOTE_ON-> any node | `remember`, `recall` | `sovctx_remember`, `sovctx_recall` | Note nodes (after writes) |
| Interop | Move the graph elsewhere | all | `export-neo4j`, `tools/verify_neo4j.py` | - | - |
| Reach | Everything within N hops of this statute, any domain | quantified path pattern over RESTS_ON | `qpp`, `stale-chains` | `sovctx_qpp`, `sovctx_stale_chains` | Paths tab |
| History | What did this provision look like on a date? | Event -AMENDS-> Statute, Event -OUTDATES-> Opinion, typed dates | `timeline`, `as-of`, `events` | `sovctx_timeline`, `sovctx_as_of`, `sovctx_events` | Timeline tab |
| Jurisdiction | Which counties are near here; what rests in this state? | Jurisdiction GEOID, PART_OF, IN_JURISDICTION, point.distance | `nearby`, `geoid`, `jurisdictions` | `sovctx_nearby`, `sovctx_geoid`, `sovctx_jurisdictions` | Map tab |
| Alignment | Which node is "IRC § 3402", and what authority backs it? | canonical key, ALIGNED_TO Authority, ontology/alignment.ttl | `resolve`, `align-report` | `sovctx_resolve`, `sovctx_align_report` | Alignment tab |

## Domain alignment
| Domain | Dependent | Support | Stale signal | Source |
|---|---|---|---|---|
| Law (primary) | Opinion | Statute | statute amended after the decision year | CAP (CC0) via an earlier extraction pipeline |
| Finance | Rule, Computation | Statute, Source (IRS Pub 15-T) | statute amended in the 24 months before the corpus snapshot (review flag; 1 of 6 rules today); shares Statute nodes with law | public statutes, the finance pack data |
| Health (synthetic) | OrderSet, Recommendation | Recommendation, Study | study retracted; recommendation withdrawn or superseded | generated, `synthetic: true` |
| Proofs and specs | Claim, Decl | Decl | claim not proved | claims.yaml, Lean sources |
Queries: `at-risk --domain <d>`, `dependents <id>`, `rests-on <id>`; MCP: `sovctx_at_risk`, `sovctx_dependents`, `sovctx_rests_on`; browser: the four tabs in `explorer/standalone.html`.
