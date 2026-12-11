---
title: Judging map
description: "Where each hackathon criterion is met in this repo"
type: reference
status: stable
verified: 2026-12-10 on d7d0389
prerequisites: []
related:
  - docs/MAP.md
  - docs/MEASURED.md
  - docs/EXCLUDED.md
---
# Judging map

Where each judging criterion (hackathon rules, section 5) is answered in this repo, and what a judge can run to check it.
Every number is on [MEASURED.md](MEASURED.md) or comes from `tools/facts.py`.

| Criterion (points) | What answers it | Check it yourself |
|---|---|---|
| Relate and connected context (30) | One relationship, `(dependent)-[:RESTS_ON]->(support)`, plus dated `Event`s, in one single-file store. Quantified path patterns, typed dates, vector + full-text, `shortestPath`, transactions, WASM page. Two clocks: valid time (`as-of`) and record time (`believed`). | `sovctx why opinion:cap:9488519 --mode table`; README "What was true, and what did the log believe?" |
| Functionality and completeness (25) | CLI, MCP (12 core tools of 62), offline WASM page, chat with the Cypher behind each answer, forks and a reconciler for agents. 415 tests collected; contract and drift checks. | `make test`; `python tools/check_measured.py`; `sovctx demo all` |
| Usefulness (20) | A reviewer sees which decisions rest on a statute amended after they were decided (220 of 654), with a proof for each flag and an honest strength (24 of 291 have direct amendment history). | `sovctx --mode table agenda --domain law` |
| Documentation and reproducibility (15) | README in the hackathon template order, three-step quick start that needs no key (checked from a clean clone), committed store with a recorded hash, measured records with command and machine. | `pip install -e .` then the three steps; `python -m sovctx.integrity store/sovctx.rl` |
| Creativity (10) | The pattern is the same across law, tax, health and agent work, so one query shape answers "what has lost its footing?" in each. | README "One theme, four lenses" |

## What we did not claim
The SEC non-reliance precision and recall are reported by the author and not reproducible here. The flag does not check
whether an amendment touched the cited subsection. Health data is synthetic. Agents in the coordination benchmark are simulated.

See also: [MAP](MAP.md), [MEASURED](MEASURED.md), [EXCLUDED](EXCLUDED.md). Terms: [GLOSSARY](GLOSSARY.md).
