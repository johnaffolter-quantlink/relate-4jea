## ADDED Requirements
### Requirement: Measured comparison
The live run SHALL report per condition, mean and sd over seeds: duplicate filings, findings that match ground truth, findings recorded without a
successful read, lease and publish refusals, queries reused, Cypher written and failed, turns, tokens.
#### Scenario: No model configured
- WHEN no API key, loopback URL or GGUF is set
- THEN `demo_live.sh` replays the recorded log and prints the recorded results
### Requirement: Ground truth
A finding SHALL count as accurate only if it names the filer and the number of facts that lost footing computed from the graph.
