## ADDED Requirements
### Requirement: Amendment events with precision
Each amendment SHALL be an Event node with ISO-8601 `at`, `precision` in day|month|year, `recorded` (when the source was read) and `evidence` text from the source.
#### Scenario: day and year precision
- **WHEN** a history note gives an effective date
- **THEN** the event has precision day; when it gives only a session year the event has precision year
### Requirement: Event ordering and reach
Events on one provision SHALL be chained with NEXT in time order. An event SHALL OUTDATE each decision that rests on the provision and was decided before the event, with `lag_days`.
#### Scenario: as-of query
- **WHEN** the graph is asked what rested on a provision as of a date
- **THEN** decisions decided on or before the date are returned and later amendments are listed as not yet in force
### Requirement: Review signal for rules
A finance rule SHALL carry review=true on its RESTS_ON edge when its statute has an amendment effective within 24 months before the corpus snapshot date.
#### Scenario: Colorado filing rule
- **WHEN** C.R.S. 39-26-105 has an event within the window
- **THEN** the rule's edge is flagged with the event date in review_reason
