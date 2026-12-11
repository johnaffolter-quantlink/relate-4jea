# sovctx: has the law under this decision changed since?

sovctx finds the court decisions that rest on a statute amended after they were decided, and shows the path that proves it.
It runs offline from one embedded Relate file (`store/sovctx.rl`), with no server, model or key.

Hackathon entry for Relate by Neo4j ("Context, connected"). Not an official Neo4j product.

## Who it is for
A tax or appellate lawyer, or their research agent, about to cite a decision. The question is whether that decision
interpreted a statute that has been amended since, so its reasoning may rest on text that no longer applies.

| Step | You run | You get | You then |
|---|---|---|---|
| 1. What to re-read first | `sovctx agenda --domain law` | a ranked table: decision, the statute it rests on, when that statute changed, days later, strength | start at the top |
| 2. Why, with proof | `sovctx why opinion:cap:9488519` | the `RESTS_ON` path, the dated amendment `Event`, the rule that fired | re-read the amended section against the holding |
| 3. Keep the check | `sovctx receipt <id> > r.json`, later `sovctx recheck r.json` | "same", or what changed since you looked | recheck before filing; distinguish or drop the case |

The time it saves: the store links 654 decisions to statutes over 2,065 `RESTS_ON` edges. By hand, each edge means opening
that section's amendment history and comparing dates. Here one command ranks all of them in well under a second
(`time sovctx agenda`). A flag means "check this", not "this is wrong": it does not know which subsection an amendment
touched, so it over-flags compared with a citator. A research agent gets the same two steps as MCP tools
(`sovctx_agenda`, `sovctx_why`; see [docs/MCP.md](docs/MCP.md)).

## Quick start (fresh clone, Python 3.10+)
```bash
make setup && . .venv/bin/activate   # venv with relate-db 1.6.0; adds the sovctx and sovctx-mcp commands
make first                           # one flagged decision with its proof
make app                             # page + chat on http://127.0.0.1:8765, no model or key
```
No terminal at all: open `explorer/standalone.html` in a browser (offline; Relate runs as WebAssembly in the tab). It opens
on the guided check: what you relied on, the answer with its proof path and measured line, then what else rests on it.
`sovctx agenda` prints the short table; `sovctx agenda --mode json` prints every field for agents.

![Overview: 220 of 654 decisions rest on a statute amended after the decision, and the graph behind one statute](demo/screens/overview.png)
<sub>Screenshot from the 2026-12-10 build; the side navigation has changed since, the counts have not.</sub>

## What's new here
- **Staleness is a graph property.** `(dependent)-[:RESTS_ON]->(support)` plus dated `(:Event)-[:AMENDS]->(:Statute)`. Three deterministic rules (R1 stale support, R2 inherited over 1 to 4 hops by a quantified path pattern, R3 review window) derive every flag on read, with premises and a strength. `src/sovctx/reason.py`
- **The whole graph is rebuilt in the browser tab.** `explorer/standalone.html` is one offline file carrying the Relate WASM engine and the store's nodes and edges, loaded with Cypher when the page opens. `explorer/wasm_template.html`
- **The page keeps its own UI in a second Relate graph.** Templates, queries, state and labels become `UiTemplate`, `UiQuery`, `UiState` and `UiLabel` nodes linked by `BINDS_STATE` and `USES_QUERY`, read back with Cypher. `explorer/landscape_view.js` (`uiGraph`)
- **Agents coordinate through leases stored in the graph.** Three simulated agents took 10.85 of 24 root causes twice without leases, 0 with them. `src/sovctx/coord.py`
- **Code mode for agents.** One short program over a read-only graph API instead of many tool calls: 73 to 14 calls, 115,942 to 32,992 input tokens, same answers. `harness/src/sovharness/codemode.py`
- **Deterministic first, models optional and local first.** Chat answers with rules that pick a read-only tool; a local OpenAI-compatible server on 127.0.0.1 is used if found; a remote model needs `SOVCTX_ALLOW_REMOTE=1` or `--allow-remote`. `src/sovctx/agent.py`, `src/sovctx/decide.py`

## How it uses Relate
- **Embedded single file.** `relate.connect("store/sovctx.rl")` in-process; `src/sovctx/db.py` queues openers because a `.rl` file allows one at a time. 3,023 nodes, 6,344 edges. MCP agent writes go to forks in `store/work/`, never this file.
- **Cypher does the reasoning.** Quantified path patterns for inherited staleness, typed `date` and `duration`, `point.distance` over jurisdictions, vector and full-text indexes, parameters everywhere. The page and chat show the Cypher behind every answer.
- **Relate WASM in the tab.** The offline page runs the same Cypher on the same graph with no server.
- **A second Relate graph for the UI.** The page's own bindings live in their own in-tab graph (above).
- **Optional:** Relate's own MCP server, the HTTP Query API and read-only Bolt need the Relate CLI: [docs/SERVE.md](docs/SERVE.md).

## Measured
Every number below is in the record it cites; `python3 tools/check_measured.py` prints `ok` when they all match the
committed store. Small and author-written; details in [docs/MEASURED.md](docs/MEASURED.md).

| What | Result | Record (date) |
|---|---|---|
| Decisions resting on a statute amended after they were decided | 220 of 654 (34%) | `docs/measured/20261210-headline.json` (2026-12-10) |
| Law flags with strong evidence: the amendment is parsed from the statute's own public history | 24 of 291 | `docs/measured/20261210-evidence.json` (2026-12-10) |
| Root causes taken twice by 3 simulated agents over 20 seeds: no coordination, then leases | 10.85 of 24, then 0 of 24, at 43.9 claim calls | `docs/measured/20261210-coordination.json` (2026-12-10) |
| Tool calling against code mode, 7 tasks, answers equal | 73 to 14 calls; 115,942 to 32,992 input tokens (-72%) | `docs/measured/20261210-codemode.json` (2026-12-10) |

## The same check, other examples
The rules are not specific to law. Tax rules resting on the same statutes, synthetic health order sets resting on a
retracted study, a clinical lens, 21 public data packs and agent work all use `RESTS_ON`: [docs/LENSES.md](docs/LENSES.md).
Each is a plugin beside one core, the guided check: one manifest in `plugins/manifests/`, listed with `sovctx plugins`
([docs/PLUGINS.md](docs/PLUGINS.md)).

## More docs
- [docs/REFERENCE.md](docs/REFERENCE.md): data model, how a flag is derived, the page tour, CLI, MCP and chat verbs, development, disclosures.
- [docs/MCP.md](docs/MCP.md): agents over MCP, `mcp.json`, Relate's optional MCP server.
- [docs/MODELS.md](docs/MODELS.md): optional local or hosted models, and where keys go.
- [docs/EXTEND.md](docs/EXTEND.md): import your own decisions from a CSV and a mapping file.
- [docs/DEPLOY.md](docs/DEPLOY.md), [docs/SERVE.md](docs/SERVE.md), [docs/MAP.md](docs/MAP.md), [bench/README.md](bench/README.md).

Development: `make test` (about 90 seconds), `make lint`, `make help` for every target.

## Not advice, and limits
Legal information, not legal advice; check official sources and a licensed attorney before relying on anything here.
Not investment, tax or accounting advice. Not medical advice, diagnosis or treatment; the health data is synthetic or
de-identified public survey data. Only 24 of 291 law flags have the amendment in the statute's own history; the rest rely
on the decision data's amendment year and are marked weaker. Built with Claude Code and Codex under the author's direction;
disclosures in [docs/REFERENCE.md](docs/REFERENCE.md#disclosures-and-limits). MIT license; third-party data keeps its own.
