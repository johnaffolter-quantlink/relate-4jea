## ADDED Requirements
### Requirement: Derivations carry proofs
Every derived conclusion SHALL name its rule, list its premises, and carry a strength in (0, 1].
#### Scenario: Strong versus weak basis
- WHEN a law flag has an amendment event from corpus history after the decision
- THEN its strength is higher than a flag that rests on decision metadata alone
### Requirement: Review memory
A verdict SHALL require a reason and be stored as a Disposition node linked to its target; settled items SHALL leave the agenda.
#### Scenario: Confirmed item leaves the queue
- WHEN an agent records `confirmed` with a reason
- THEN `agenda` no longer lists the node and `why` shows the verdict
### Requirement: Bounded improvement
The improvement loop SHALL change parameters only with at least 20 labels and a held-out F1 gain of at least 0.02, and SHALL log every round.
#### Scenario: No labels
- WHEN fewer than 20 labels exist
- THEN the loop records `no change` and edits nothing
### Requirement: Fact audit
`audit` SHALL report contradictions (event before decision, missed outdating, untyped dates) with a named repair and SHALL NOT change the graph.
