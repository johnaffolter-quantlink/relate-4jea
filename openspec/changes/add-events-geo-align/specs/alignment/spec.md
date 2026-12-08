## ADDED Requirements
### Requirement: Canonical citation keys
Every statute SHALL have a canonical key independent of spelling; free text SHALL resolve to the node by that key and report the method.
#### Scenario: variants
- **WHEN** "26 USC 3402" and "26 U.S.C. § 3402(a)" are resolved
- **THEN** both return the same node
### Requirement: Authority alignment
A statute found in the public corpus SHALL have an Authority node and an ALIGNED_TO edge carrying method and corpus id; unaligned statutes SHALL be reported as such, not guessed.
#### Scenario: report
- **WHEN** the alignment report runs
- **THEN** it states aligned and unaligned counts by jurisdiction
### Requirement: Ontology mapping
Labels and relationships SHALL map to published vocabularies (SKOS match properties) in ontology/alignment.ttl, and the file SHALL parse.
