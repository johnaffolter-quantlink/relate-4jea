# Pack: real retracted papers and the articles that cite them
40 retracted medical papers (retraction notice dates from Crossref) and 234 OpenAlex articles that cite them. Facts and bibliographic metadata only (titles, DOIs, dates, counts), no abstracts. Sources: OpenAlex (CC0-1.0), Crossref REST (metadata facts, CC0). Retrieved 2026-12-08.

Load into a copy of the store (it is not in the committed store, so the page stays small and its synthetic health lens unchanged):
```bash
sovctx fork --out /tmp/health.rl --agent me
sovctx --db /tmp/health.rl pack packs/health-retractions            # dry run
sovctx --db /tmp/health.rl pack packs/health-retractions --apply --domain health \
  --stale-where "b.retracted = true AND r.cited_before_retraction = true"
sovctx --db /tmp/health.rl --mode table at-risk --domain health
```
Caveats: a citation is weak evidence of reliance (edge strength 0.5); 2 of 40 notices have no matched date; the notice, not the science, is the event (a retracted paper may be republished). Not medical advice.
