# Video script (about 110 s, record it yourself; the video must be your own work)
An editable recording script is also available: `node demo/record.js /absolute/output-directory` (Playwright and Chrome required; `CHROME` and `PLAYWRIGHT_MODULE` may name their locations). It records the current offline page with captions, including the question box, source navigation, an absent citation, the four-lens story and the recorded agent replay. Convert its WebM with ffmpeg as described in the script. When using an existing Chrome installation, also run `npx playwright install ffmpeg` for the recorder. It makes no model calls. Review and approve the cut before submitting it.

Open `explorer/standalone.html` full screen. Terminal ready in the repo root with the venv active (`pip install -e .`). For the Chat step run `make app` and open http://127.0.0.1:8765 in a second window.
| t | Say | Show |
|---|---|---|
| 0:00 | "220 of 654 court decisions rest on a statute amended after they were decided. A vector search can't tell you that. A graph can." | Canvas: search a statute; the decisions that rest on it appear with a plain count; Simulate change shows the ripple banner |
| 0:20 | "654 real public decisions, 1,079 statutes, 606 dated amendment events, all in one Relate file. This page is Relate running as WebAssembly. No server, works offline." | Point at the masthead line; open Query lab, run the first query |
| 0:35 | "Ask what to review first. Every flag has a proof: the rule, the path through the graph, and how sure we are. Only 24 of 291 law flags have amendment history behind them. The page says so." | Review tab: open one flag; show strength and the Cypher |
| 0:55 | "Same shape in tax and in synthetic health data: one relationship, RESTS_ON." | Ask tab: finance question, then health |
| 1:05 | "Ask in words. Every answer shows the Cypher behind it, and it works without a model. Agents get the same tools over MCP: 12 core tools." | Run `make app` first. Chat tab: ask "what is at risk in law?", open "How this was found"; then a terminal `sovctx_at_risk` call |
| 1:20 | "Each agent works in its own private Relate copy. One reconciler merges decisions back, with disputes surfaced, and emits a script for the shared Neo4j layer." | Terminal: fork, review, delta, merge, delta-cypher (pre-typed) |
| 1:40 | "Local-first, honest about its limits, and the repo is public. Link below." | README header |


## Optional extra step: an agent from scratch
`python3 demo/agent_from_scratch.py` (about 10 s): a fresh agent lists the MCP tools, loads the skill file, guides and query templates, runs agenda, why and review on a scratch copy, and shows its own recorded call. Real MCP calls, no model. A captioned recording is in the project files (agent-from-scratch.mp4, 29 s).

### Agent loop (plan, recurse, filter, rerank, act, next step)

`python3 demo/agent_loop.py --rounds 3` runs real MCP calls on a scratch copy: it reads the agenda, filters weak flags, recurses over dependents, reranks by strength x blast radius, records a review, then re-reads the agenda to choose again. No model is called; add `--live` (needs `OPENROUTER_API_KEY` or `SOVCTX_LLM_KEY` in the environment) and a real model judges the top 3 each round; any failure falls back to the rules.
