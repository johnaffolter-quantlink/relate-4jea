## ADDED Requirements
### Requirement: Deterministic ingest
Ingest SHALL rebuild the store from corpus/ with identical node and edge counts on every run.
#### Scenario: rebuild
- **WHEN** ingest runs twice on the same corpus
- **THEN** counts per label and relationship type are equal
### Requirement: Derived edges only
Every edge SHALL be derived from file content (names, imports, checkboxes, text mentions), never invented.
#### Scenario: theorem usage
- **WHEN** a Lean declaration body names another declaration
- **THEN** a USES edge exists between them
### Requirement: Dangling references are data
A claim citing a Lean name absent from source SHALL be stored as a DanglingRef flag, not dropped.
#### Scenario: missing theorem
- **WHEN** claims.yaml cites a name not defined in any .lean file
- **THEN** the claim has dangling=true and appears in the stale query
