## ADDED Requirements
### Requirement: Agents write notes into the graph
`remember` SHALL create a Note node attached to an existing node, in one transaction.
#### Scenario: note on claim
- **WHEN** an agent remembers text on claim:proofdemo:eq1
- **THEN** `recall` on that id returns the note with author and timestamp
### Requirement: Unknown targets fail
#### Scenario: bad id
- **WHEN** the target id does not exist
- **THEN** nothing is written and the error lists close matches
