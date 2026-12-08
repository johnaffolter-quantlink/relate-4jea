## ADDED Requirements
### Requirement: GEOID hierarchy
Jurisdictions SHALL carry Census GEOIDs: 2 digits for a state, 5 for a county (state FIPS plus county FIPS), joined by PART_OF.
#### Scenario: county to state
- **WHEN** a county GEOID is parsed
- **THEN** its first two digits equal its state GEOID
### Requirement: Spatial values
Jurisdictions SHALL expose a Relate point `loc` so distance and bounding-box predicates run in Cypher.
#### Scenario: nearby
- **WHEN** counties within a radius of a point are asked
- **THEN** point.distance filters them in one statement
