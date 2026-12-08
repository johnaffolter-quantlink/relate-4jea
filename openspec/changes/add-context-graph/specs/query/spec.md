## ADDED Requirements
### Requirement: Agent-ready results
Queries SHALL return JSON with columns, rows, truncated, and a hint on error; default row limit 50.
#### Scenario: over limit
- **WHEN** a result exceeds the limit
- **THEN** truncated=true and rows are cut to the limit
### Requirement: Impact analysis
`impact <id>` SHALL list transitive dependents and the claims, changes and projects they reach.
#### Scenario: theorem change
- **WHEN** a base lemma is named
- **THEN** every declaration reaching it via USES and every claim proved by those is listed
### Requirement: Read-only cypher
`cypher` SHALL reject write clauses unless --write is given.
#### Scenario: delete attempt
- **WHEN** a statement contains DELETE without --write
- **THEN** exit code 6 and a hint naming --write
