# Review suggestions from a decision model (spec only, not built)

A reviewer deciding confirmed, dismissed or needs-info reads the same evidence the page already shows: the
`RESTS_ON` path, the dated amendment, interprets or cites. A decision model could read that evidence and say which
verdict it supports, with probabilities, so the reviewer starts from a suggestion rather than a blank form.

- `sovctx review suggest <id>` builds the node's evidence (the same object `sovctx why` prints) and asks one `choice`
  question, with the options `confirmed`, `dismissed` and `needs-info` and their descriptions, through the AI Gateway
  Decisions API (`POST https://ai-gateway.vercel.sh/v1/decisions`). An optional `score` question asks how strong the
  evidence is.
- Off unless both are true: `AI_GATEWAY_API_KEY` is set and the person passes `--allow-network`. The explorer never
  calls it; the offline page stays offline. What leaves the machine is printed first: the node id and the evidence
  object, never the store.
- The answer is printed as a suggestion: the choice, each option's probability, the model that ran and its cost. It is
  never written as a receipt. A person still records the verdict and its reason, and the receipt says nothing about
  the model.
- An uncertain answer (top probability under a threshold, set in `params()`) is shown as "no suggestion".
- Checks: a recorded response fixture for the request and response shapes (no network in tests); a test that nothing
  is sent without both the key and `--allow-network`; a test that a suggestion never creates a receipt.
- Not in scope: automatic verdicts, batch suggestions over the agenda, any model call from the browser.
