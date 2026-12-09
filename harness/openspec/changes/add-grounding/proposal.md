# Change: add-grounding (+ providers, MCP 2026-07-28)
Owner: J. Why: small models invent numbers and names (recorded run: every baseline finding had invented or contradicted values).
Prompting does not fix that; a check the model cannot talk its way past does. What:
- grounding: every number, date, entity and node id in model text must match a row a tool returned this session AND a
  deterministic re-run on an ontology-valid path; score with visible parts; citation-or-abstain gate on findings.
- providers: one registry for in-process GGUF, loopback servers, gateways and Anthropic; remote is opt-in and privacy-pinned.
- MCP: answer 2026-07-28 stateless requests and server/discover while keeping older clients working.
Ontology: claims map to predicates with a fixed (:A)-[:T]->(:B) path and subject type/alignment class (FIBO for finance);
a Finding carries grounding_score/grade (prov:Entity with a quality annotation).
