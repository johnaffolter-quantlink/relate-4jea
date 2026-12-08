## ADDED Requirements
### Requirement: Public or synthetic data only
Every pack SHALL record its source and license; health data SHALL carry synthetic=true on every node.
#### Scenario: health node
- **WHEN** a Health pack node is queried
- **THEN** synthetic is true
### Requirement: Law staleness signal
A decision SHALL be flagged at risk when a statute it interprets was amended after its decision date, using the source's own status_signals.
#### Scenario: amended statute
- **WHEN** a statute lists amendment years later than a decision's year
- **THEN** impact on that statute lists the decision with its decision year
