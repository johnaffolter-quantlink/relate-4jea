# Add an end-to-end answer trace

## Why
J asked for deeper tracing, logic gates, decision probabilities and rubric tracing end to end, with alignment checks. Today the pieces exist separately (router, plan, Cypher guard, Trust badge, receipt, ToolCall records) but no single record shows how one answer was reached and which check stopped it.

## What changes
- `sovharness.answer_trace`: one trace per answer, nine steps, seven gates (clear, safe, found, covers, badge, receipt, aligned), verdict answer | check_this | ask_back | out_of_scope.
- Route scores: a probability per candidate intent (fitted softmax, with the fit and its error reported), plus a words-only score that marks close calls.
- Alignment: slot kinds, query labels and relationship types against the ontology spec and store schema, evidence labels against the intent's classes (and the domain's RESTS_ON pattern), link edges against spec/links/links.yaml, claim fact types.
- Trust badge: new law predicates (amendment_count, dependents_total, outdated_by_date with a date parameter, supports_total, stale_supports, state_flagged, state_decisions); id claims carry their evidence row. Predicates may take extra parameters.
- MCP tool `sovctx_trace` (default profile), saved on the session's ToolCall in the working copy, json-render view, plugin manifest `trace`.

## Ontology mapping
Session, ToolCall, Tool (sovctx.trace, PROV-O Activity); TraceStep (prov:Activity part, HAS_STEP); TOUCHED (prov:used). No new domain classes.
