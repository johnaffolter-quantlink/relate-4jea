# Arm prompts (bench v3)
Each trial is a fresh Sonnet agent. It answers all 13 questions in `bench/questions.json` and writes `bench/runs/<arm>-t<N>.json`:
`{"answers": {"Q1": ..., "Q13": ...}, "calls": <tool calls you made>, "minutes": <rough wall minutes>, "notes": "<anything uncertain>"}`.

Common rules: run commands with `bash -c` or `python3 ...` (the mount is noexec); do not read `bench/truth.json`, `bench/truth_raw.py`, `bench/v2-archive/` or any other run file; answer from the allowed source only; if a question cannot be answered from it, answer null and say why in notes.

## Arm "files"
Allowed: `data/` (start with `data/README.md`) and Python you write yourself. Not allowed: `store/`, `src/`, `tools/`, the sovctx CLI.

## Arm "graph"
Allowed: the sovctx CLI against `store/sovctx.rl` (`cd <repo>; PYTHONPATH=src python3 -m sovctx.cli ...`; read `README.md` and `skill/SKILL.md` for commands, `cypher` accepts read-only Cypher) and shell or Python only to post-process CLI output. Not allowed: reading `data/`, `corpus/`, `tools/`, or `src/` query code to recompute answers outside the graph.
