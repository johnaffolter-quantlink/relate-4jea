## ADDED Requirements
### Requirement: Claims resolve to the graph or are refused
Every number, date, entity name and node id in text about a subject node SHALL be classified grounded, contradicted,
unsupported or untyped, using the session ledger, a canonical re-run query and the store's schema signature.
#### Scenario: Invented number
- WHEN a finding says 19 facts lost footing and the re-run says 15
- THEN the claim is contradicted, the verdict is abstain and the reason names the graph value
#### Scenario: Right by luck
- WHEN a claim matches the graph but no tool result this session contained it
- THEN it is unsupported and the verdict is abstain
### Requirement: Score with parts
The score SHALL be 0.4 support + 0.2 ontology + 0.2 reproduced + 0.2 freshness, returned with its parts, per-claim
flags (cited, exists, reproduced, fresh, schema_ok, entity_band) and a why-trust path; accept iff no claim is
contradicted, unsupported or untyped, one claim is grounded and the exact score >= 0.8.
#### Scenario: Threshold monotone
- WHEN the acceptance threshold is raised
- THEN the set of accepted texts does not grow
### Requirement: Gate on writes
sovctx_finding and the live record_finding (grounded conditions) SHALL refuse abstained findings with exit 6, kind ungrounded.
### Requirement: Surfaces
The score SHALL be available from the CLI (python3 -m sovharness.grounding), MCP (sovctx_ground; sovctx_ask with draft)
and on stored Finding nodes (grounding_score, grounding_grade).
