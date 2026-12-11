# With and without the graph (v3)
Thirteen questions across law, finance, geography, time, alignment and synthetic health (`questions.json`). Four fresh Sonnet agents, two trials per arm (`PROMPTS.md`):
- **files**: only `data/` (the raw inputs the graph was built from) and Python the agent writes.
- **graph**: only the `sovctx` CLI over the committed Relate store.

Ground truth (`truth.json`) is computed by `truth_raw.py` from the raw data files alone: no store, no loader, no sovctx import, its own citation mapper and haversine. One input is shared with the graph, `data/align/authority.json` (amendment events parsed from the public corpus); Q1, Q2, Q6, Q8, Q12 and Q13 depend on it.

| run | correct | tool calls | notes |
|---|---|---|---|
| files-t1 | 11 / 13 | 8 | missed Q2, Q8 |
| files-t2 | 11 / 13 | 7 | missed Q2, Q8 |
| graph-t1 | 13 / 13 | 10 | |
| graph-t2 | 13 / 13 | 10 | |

Score again with `python3 bench/score.py bench/runs/files-t*.json bench/runs/graph-t*.json` (the other files in
`bench/runs/` are other experiments and score 0 here); raw answers and the agents' own notes are in `bench/runs/`.

Reading it fairly:
- Both files agents made the same mistake on the two "flagged" questions: they judged each decision only by the amendment years listed on that decision, not by the amendments recorded for the statute across all decisions and the corpus history. The graph stores that union once as `Event` nodes, so its answers followed. This is a real advantage (the rule lives in one place) and also a definitional trap that a careful analyst could avoid with more code; the files agents were not slower on the questions they got right.
- The graph arm used more tool calls (10 against 7 to 8). It is not cheaper in steps.
- The agreement of the raw truth with the graph on Q2 (131 flagged Texas decisions) is a check on the loader, because the truth script shares no code with it.
- Small: 13 questions, 2 trials per arm, one model. The questions were written by the repo author with knowledge of the graph. The arms' source restrictions are enforced by instruction, not by sandbox.
- Only the v3 runs are kept in this repo; the earlier eight-question runs are not included.
