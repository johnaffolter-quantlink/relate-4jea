## ADDED Requirements

### Requirement: One trace per answer
The system SHALL produce, for any question, a trace with the steps question, route, plan, evidence, covers, badge, receipt, alignment and verdict, each gate stating pass or not and why in plain words.

#### Scenario: Answer
- WHEN a question is clear, its program and queries pass the read-only check, the graph returns evidence, the answer covers the intent, the Trust badge accepts, the receipt re-checks as unchanged, and every alignment check matches
- THEN the verdict is answer

#### Scenario: Wrong number
- WHEN a draft states a number the graph does not reproduce
- THEN the badge gate does not pass, the verdict is check_this, and the reply says to use the values the query returned

#### Scenario: Unclear or advice
- WHEN the question names no law, decision or state, THEN the verdict is ask_back with the question to ask
- WHEN the question asks what to do, THEN the verdict is out_of_scope

### Requirement: Decision scores are labelled as a guide
Route probabilities SHALL come with the data they were fitted on, the accuracy and calibration error on the check set, and a note when the rules were tuned on that set.

### Requirement: Alignment
Each slot SHALL point at a node of the expected class; each query label and relationship type SHALL exist in the ontology spec or store schema; each link edge of a kind in spec/links/links.yaml SHALL carry that kind's required properties and provenance; a mismatch fails the aligned gate and names the step.

### Requirement: Stored on the session
With save, the trace SHALL be written to the agent's working copy as a ToolCall (status read) with TraceStep nodes and TOUCHED edges to the evidence; the committed store is never written.
