## ADDED Requirements
### Requirement: Unified dependency
Each domain SHALL expose RESTS_ON edges from a dependent to what supports it, with prov naming the source field.
#### Scenario: cross-domain impact
- **WHEN** impact is asked for a statute
- **THEN** results include dependents from every domain that rests on it, labelled by domain
