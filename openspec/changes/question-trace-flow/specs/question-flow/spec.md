## ADDED Requirements

### Requirement: One question-first entry
The page SHALL open Ask by default and group Question, Templates, Query and Trace under that entry. Existing #answer, #templates, #lab and lens links SHALL continue to work.

#### Scenario: Follow a source
- WHEN a person asks a question, opens its source and returns to Ask
- THEN the same question, answer execution and input state remain available.

#### Scenario: Edit the underlying query
- WHEN a person opens Query from an answer
- THEN its statement and parameters match an executed answer part; editing and running it produces a distinct browser run trace.

### Requirement: Trace provenance
The page SHALL distinguish a browser execution, a separate native backend check and a recorded example. Unsupported or unrun checks SHALL NOT appear as passing gates. Trace rows, parameters and source references SHALL come from the actual execution.

#### Scenario: Full local checks
- WHEN the served page requests a native check
- THEN the existing answer_trace.build runs on a read-only connection, without saving a trace or changing the committed store.
- AND missing, oversized or unsupported request inputs are refused.

### Requirement: Responsive shell
All primary destinations SHALL remain reachable by keyboard. The phone menu SHALL expose its state, close with Escape or navigation, and retain readable full labels. Query inputs, trace tables and long metric values SHALL fit the viewport or scroll within their own region.
