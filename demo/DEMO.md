# Video script (about 110 s, record it yourself; the video must be your own work)
Open `explorer/standalone.html` full screen. Terminal ready in the repo root with the venv active (`pip install -e .`). For the Chat step run `make app` and open http://127.0.0.1:8765 in a second window.
| t | Say | Show |
|---|---|---|
| 0:00 | "In 2008 a Colorado court decided a case under a tax statute. In 2026 that statute has been amended twice. Is the case still good law? A vector search can't tell you. A graph can." | Explore tab, Spacetime: slide the date past the amendments; the decision turns red |
| 0:20 | "654 real public decisions, 1,079 statutes, 606 dated amendment events, all in one Relate file. This page is Relate running as WebAssembly. No server, works offline." | Point at the masthead line; open Query lab, run the first query |
| 0:35 | "Ask what to review first. Every flag has a proof: the rule, the path through the graph, and how sure we are. Only 24 of 291 law flags have amendment history behind them. The page says so." | Review tab: open one flag; show strength and the Cypher |
| 0:55 | "Same shape in tax and in synthetic health data: one relationship, RESTS_ON." | Ask tab: finance question, then health |
| 1:05 | "Ask in words. Every answer shows the Cypher behind it, and it works without a model. Agents get the same tools over MCP: 12 core tools." | Run `make app` first. Chat tab: ask "what is at risk in law?", open "Behind this answer"; then a terminal `sovctx_at_risk` call |
| 1:20 | "Each agent works in its own private Relate copy. One reconciler merges decisions back, with disputes surfaced, and emits a script for the shared Neo4j layer." | Terminal: fork, review, delta, merge, delta-cypher (pre-typed) |
| 1:40 | "Local-first, honest about its limits, and the repo is public. Link below." | README header |
