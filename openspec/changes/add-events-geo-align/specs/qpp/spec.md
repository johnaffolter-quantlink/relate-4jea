## ADDED Requirements
### Requirement: Quantified path pattern queries
The tool SHALL expose bounded quantified path patterns over RESTS_ON, with a hop limit, and return the path length.
#### Scenario: reach
- **WHEN** reach is asked for a statute with 1..4 hops
- **THEN** each dependent is returned with its minimum hop count and domain
