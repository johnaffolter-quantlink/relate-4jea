## ADDED Requirements
### Requirement: Closed intent catalogue
Each question SHALL map to one intent from a closed set (good_law, what_changed, blast_radius, as_of, review_queue, forecast,
jurisdiction, out_of_scope) with extracted slots, or to `unclear` with the missing slot named.
#### Scenario: Missing slot
- WHEN a question asks what changed but names no provision
- THEN the result is `unclear` with `missing: statute`
### Requirement: Verified answers
An answer SHALL pass `verify` only if every required field for its intent is present, every cited id exists in the graph,
and any cited provision carries its last amendment date or stale status.
#### Scenario: Dropped staleness
- WHEN a good_law answer omits `last_amended`
- THEN verify reports `missing: last_amended`
### Requirement: No advice
An `out_of_scope` question (asks what to do, whether to sue, file, sign) SHALL return the notice and no graph answer.
