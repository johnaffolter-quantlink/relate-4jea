# Page component: grounding badge + "why trust this" (spec for the build thread)

Data: output of `sovharness.grounding.ground()` (also `sovctx_ground`, `sovctx_ask` with `draft`, Finding nodes'
`grounding_score` / `grounding_grade`, and `live/runs/*/grounding_rescore.json` per finding).

## Badge (inline, next to any answer or finding)
- Text: `GROUNDED 1.00` / `PARTIAL 0.62` / `UNGROUNDED 0.20`. Never the number alone.
- Colour by grade, not score: grounded = success token, partial = warning, ungrounded = danger. Icon + text, so it reads
  without colour (axe-clean like the rest of the page).
- Under it, one line of counts: `4 grounded · 0 contradicted · 0 unsupported · 0 untyped · as of 2024-11-18`.
- Tooltip: `support 1.00 · ontology 1.00 · reproduced 1.00 · fresh 1.00` with the weights (0.4/0.2/0.2/0.2).

## "Why trust this" panel (click the badge)
One row per claim, in text order:
| claim | status chip | evidence | graph | source |
|---|---|---|---|---|
| `15` (facts lost footing) | grounded | `query:a663…` row `facts_lost_footing=15` | `(:Fact)-[:RESTS_ON {stale}]->(:Filing)` re-run = 15 | 8-K event + EDGAR link, as-of date |
- Contradicted rows show the graph value beside the claimed one (`said 19 · graph 15`), red chip.
- Unsupported rows say "not in any result this session"; untyped rows say "no predicate for this number".
- Graph cell is a link that opens the Explorer tab on the subject with the path highlighted.
- Footer: `Citation or abstain: a finding with any non-grounded claim is not recorded.`

## Live demo lane (frames.json + grounding_rescore.json)
- On each `finding` frame, show the badge on the filing node; refused findings (grounded condition) flash the reason.
- Side-by-side counter: invented numbers published (baseline vs grounded) from results.json.

## Fields (stable names)
`score, parts{support,ontology,reproduced,freshness}, weights, grade, verdict, counts{grounded,contradicted,unsupported,untyped},
flags{cited,exists,reproduced,fresh,schema_ok,claims}, claims[{kind,said,predicate,status,cited,exists,reproduced,fresh,schema_ok,
entity_band?,evidence{ledger,tool,query,params,column,value},graph{path,subject,value,query},source{id,align,url}}], reasons[],
as_of{date,event,source}, why_trust[], badge`
