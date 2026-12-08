## ADDED Requirements
### Requirement: Live Cypher in the browser
The explorer SHALL load the exported graph into Relate WASM and answer the use-case questions with Cypher executed in the page.
#### Scenario: offline run
- **WHEN** standalone.html is opened from disk
- **THEN** use-case queries return rows with no network access
