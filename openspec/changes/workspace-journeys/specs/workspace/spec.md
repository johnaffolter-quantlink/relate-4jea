## ADDED Requirements

### Requirement: Three destinations
The shell SHALL expose Ask, Canvas and Review. Query, Trace, Templates, Replay, Model and agents SHALL open inside them.
Existing hashes SHALL keep working. Every control SHALL be reachable by keyboard; phone width SHALL use drawers.

#### Scenario: Ask to Canvas to Review
- WHEN a person asks, pins the result, then opens its block in Review and records a disposition
- THEN the block keeps its statement and parameters, and the disposition receipt names them and the row ids.

### Requirement: Real bindings
Every visualisation block SHALL be bound to a bounded, parameterised, read-only Cypher statement run on the bundled Relate
WASM. A block with no result, a failing statement or an unsupported shape SHALL show an empty or error state with a retry.

#### Scenario: Brushing
- WHEN a person brushes a heatmap or timeline
- THEN linked blocks update from the in-memory selection store and no query runs during pointer movement.

### Requirement: Evidence and receipts
A disposition SHALL be stored with a receipt: statement, parameters, row ids, strength, basis and store digest. A receipt SHALL
re-run to the same row ids on the same store and SHALL say so when the store has changed.

### Requirement: Workspace document
Layout, block queries, annotations and dispositions SHALL live in one workspace document with undo and redo per user action,
exportable and importable as `.sovws`. Two editors changing different fields of one block SHALL both keep their changes.
Graph facts SHALL NOT be copied into the document.

### Requirement: Honest labels
Design specifications of visualisations SHALL be labelled as such. Synthetic or recorded data SHALL be labelled.

### Requirement: Responsive and accessible
Journeys SHALL pass at 1440, 820 and 390 px in light and dark themes, with keyboard only and no axe violations.
