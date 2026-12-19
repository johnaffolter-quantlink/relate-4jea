# sovctx: has the law under this decision changed since?

sovctx finds the court decisions that rest on a statute amended after they were decided, and shows the path that proves it.
It runs offline from one embedded Relate file (`store/sovctx.rl`), with no server, model or key.

Hackathon entry for Relate by Neo4j ("Context, connected"). Not an official Neo4j product.

## Who it is for
A tax or appellate lawyer, or their research agent, about to cite a decision. The question is whether that decision
interpreted a statute that has been amended since, so its reasoning may rest on text that no longer applies.

| Step | You run | You get | You then |
|---|---|---|---|
| 1. What to re-read first | `sovctx agenda --domain law` | a ranked table: decision, the statute it rests on, whether it interprets or only cites it, when that statute changed, days later, strength | start at the top |
| 2. Why, with proof | `sovctx why "18 P.3d 1277"` (a citation, case name or id) | the `RESTS_ON` path, the dated amendment `Event` that fired the rule, interprets or cites, and a `REPEALED` line when the section was later repealed (Cray's was, in 2004) | re-read the amended section against the holding |
| 3. Keep the check | `sovctx receipt "18 P.3d 1277" > r.json`, later `sovctx recheck r.json` | "same", or what changed since you looked | recheck before filing; distinguish or drop the case |
| Or: a whole brief | `sovctx check examples/brief.txt` (`-` reads pasted text) | one row per citation: lost footing (it interprets the amended statute), re-check (it only cites it) or still stands; several matches named; for a statute, amended or repealed | run step 2 on each flagged cite |

220 decisions carry 291 law flags (one per decision-to-statute link whose statute changed after the decision). Of the
220, 52 interpret the amended statute and 168 only cite it, so `sovctx agenda` lists the interpreting ones first ([docs/measured/20261211-interprets.json](docs/measured/20261211-interprets.json), 2026-12-11).

The time it saves: the store links 654 decisions to statutes over 2,065 `RESTS_ON` edges. By hand, each edge means opening
that section's amendment history and comparing dates. Here one command ranks all of them in well under a second
(`time sovctx agenda`). A flag means "check this", not "this is wrong": it does not know which subsection an amendment
touched, so it over-flags compared with a citator. What differs from a citator's statutory-history check: this is a local
graph you can query with Cypher, each flag carries its proof path and the rule that fired, and it runs offline, in the
browser tab too. Agents get steps 1 and 2 as MCP tools (`sovctx_agenda`, `sovctx_why`; [docs/MCP.md](docs/MCP.md)); each answer carries
`reading`, `lost-footing` or `re-check`, the same reading the CLI and the page print.

## Quick start (fresh clone, Python 3.10+)
```bash
make setup && . .venv/bin/activate   # venv with relate-db 1.6.0; adds the sovctx and sovctx-mcp commands
make first                           # sovctx why "18 P.3d 1277": Dept. of Revenue v. Cray, with its proof
make brief                           # sovctx check examples/brief.txt: every citation in a sample brief
sovctx agenda --domain law           # what to re-read first: 10 of 291 law flags, interpreting decisions first
make app                             # page + chat on http://127.0.0.1:8765, no model or key
```
No terminal at all: open `explorer/standalone.html` in a browser (offline; Relate runs as WebAssembly in the tab).
`make brief` reads 9 citations: 6 decisions (2 lost footing, 1 re-check, 2 still standing, 1 with several matches) and
3 statutes, one repealed in full. Add `--mode json` to any of these for every field an agent needs.

![Overview page: 220 of 654 decisions flagged, and the decisions resting on one statute](demo/screens/overview.png)
<sub>The Overview page from the 2026-12-10 build; the page now opens on the guided check, and Overview is one of its views.
Its "changed connections" count includes the health examples; counts by domain are in
[docs/REFERENCE.md](docs/REFERENCE.md#why-a-flag-is-believable).</sub>

## What's new here
- **Staleness is a graph path with a proof.** `(dependent)-[:RESTS_ON]->(support)` plus dated `(:Event)-[:AMENDS]->(:Statute)`. *Build time:* the import sets `stale` on a `RESTS_ON` edge whose support changed after the dependent (law: amended after the decision; health: a study retracted or a recommendation withdrawn or superseded), `review` on a finance rule whose statute changed in its review window, and `OUTDATES` edges with the lag in days. *Read time:* three deterministic rules turn those facts into flags with premises and a strength, storing nothing. R1 reads each stale edge and scores where its amendment date came from; R3 reads review edges; R2 follows a quantified path pattern 1 to 4 `RESTS_ON` hops back from those. Law's graph is one hop deep (decision to statute), so R2 adds nothing there; it fires for 8 health order sets and 1 finance computation. `src/sovctx/reason.py`
- **Receipt, then recheck: is what I relied on still true?** `sovctx receipt <id>` freezes what one item rests on, with each support's last change and a content hash; `sovctx recheck r.json` later says same, changed (and what), or tampered. `src/sovctx/reliance.py`
- **The whole graph in the browser tab.** `explorer/standalone.html` is one offline file carrying the Relate WASM engine and the store's nodes and edges, rebuilt with Cypher when the page opens. `explorer/wasm_template.html`
- **The guided check.** The page opens on three steps: what you relied on, the answer with its proof path and measured line, then what else rests on the same support. `explorer/door.js`
- **Deterministic first, models optional and local first.** Chat answers with rules that pick a read-only tool; a local OpenAI-compatible server on 127.0.0.1 is used if found; a remote model needs `SOVCTX_ALLOW_REMOTE=1`. `src/sovctx/agent.py`
- **Agent tooling, measured with scripted agents (no model).** A lease in the graph refuses a second claim on a node or anything within 3 `RESTS_ON`/`USES` hops, so 0 duplicates is by construction; the benchmark measures the cost of removing them (43.9 claim calls). Code mode runs one short program over a read-only graph API instead of many tool calls; tokens are counted with `cl100k_base` over the JSON a model would read. `src/sovctx/coord.py`, `harness/src/sovharness/codemode.py`
- **Landscape keeps its bindings in a second Relate graph.** The Landscape view (every node on one map) loads its own templates, queries, state and labels into a small separate in-tab graph, reads its node and link queries from it, and its Bindings panel lists which template binds each state key. `explorer/landscape_view.js` (`uiGraph`)
- **The canvas is a shared document you can hand to an agent.** Cards, links, groups and verdicts live in a Yjs document in the browser (IndexedDB, synced across tabs, one undo step per change), saved as a `.sovws` file that Python agents read and add to (the `ws` subcommand); a verdict carries a hash both sides recompute. `explorer/src/ws/workspace.js`, `src/sovctx/workspace.py`, [docs/WORKSPACE.md](docs/WORKSPACE.md)

## How it uses Relate
- **Embedded single file.** `relate.connect("store/sovctx.rl")` in-process; `src/sovctx/db.py` queues openers because a `.rl` file allows one at a time. 3,023 nodes, 6,344 edges. MCP agent writes go to forks in `store/work/`, never this file.
- **Cypher does the reasoning.** Quantified path patterns, typed `date` and `duration`, `point.distance`, vector and full-text indexes, parameters everywhere. The page and chat show the Cypher behind every answer.
- **Relate WASM in the tab**, the same Cypher on the same graph with no server. **Optional:** Relate's MCP server, HTTP Query API and read-only Bolt need the Relate CLI ([docs/SERVE.md](docs/SERVE.md)).

## Measured
The numbers below are the ones on [docs/MEASURED.md](docs/MEASURED.md). `python3 tools/check_measured.py` checks that each
number there appears as a string in the record it cites and that the record's store hash matches the committed store; it
does not recompute them. Small and author-written.

| What | Result | Record (date) |
|---|---|---|
| Decisions resting on a statute amended after they were decided | 220 of 654 (34%) | `docs/measured/20261210-headline.json` (2026-12-10) |
| Law flags with strong evidence: the amendment is parsed from the statute's own public history | 24 of 291 | `docs/measured/20261210-evidence.json` (2026-12-10) |
| Flagged decisions that interpret the amended statute; the rest only cite it | 52 of 220; 168 of 220 | `docs/measured/20261211-interprets.json` (2026-12-11) |
| Root causes taken twice by 3 scripted agents (seeded picks, no model) over 20 seeds: no leases, then leases | 10.85 of 24, then 0 of 24 (by construction), at 43.9 claim calls | `docs/measured/20261210-coordination.json` (2026-12-10) |
| Tool calling against code mode, 7 tasks, scripted agents (no model), answers equal | 73 to 14 calls; 115,942 to 32,992 input tokens (-72%) | `docs/measured/20261210-codemode.json` (2026-12-10) |
| Rules first, model only when needed: 13 benchmark questions and 3 guided-check chips, model mocked to count calls ([docs/EFFICIENCY.md](docs/EFFICIENCY.md)) | 16 to 12 of 16 model calls; the 4 rule answers are correct, but 3 are chips written for the router (1 of 13 benchmark); a 9-citation brief: one `check` 399 ms against nine `why` 2,160 ms (CLI) | `docs/measured/20261211-efficiency.json` (2026-12-11) |

The code-mode record was taken before the agent-steps tool stopped shadowing `sovctx_timeline` and before timeline rows
gained a `repeal` field; it has not been re-measured, so today's tool-mode token counts may differ slightly.

## The same check, other examples
Tax rules resting on the same statutes, synthetic health order sets resting on a retracted study, a clinical lens,
21 public data packs and agent work all use `RESTS_ON` ([docs/LENSES.md](docs/LENSES.md)). Each is a plugin beside one
core, the guided check with its three steps: a manifest in `plugins/manifests/`, listed by `sovctx plugins` ([docs/PLUGINS.md](docs/PLUGINS.md)).

## More docs
[docs/REFERENCE.md](docs/REFERENCE.md) (data model, how a flag is derived, page tour, CLI, MCP and chat API, disclosures),
[docs/MCP.md](docs/MCP.md), [docs/MODELS.md](docs/MODELS.md) (optional models and keys), [docs/EXTEND.md](docs/EXTEND.md)
(your own decisions from a CSV), [docs/DEPLOY.md](docs/DEPLOY.md), [docs/SERVE.md](docs/SERVE.md), [docs/MAP.md](docs/MAP.md),
[bench/README.md](bench/README.md). Development: `make test` (about 90 seconds), `make lint`, `make help`. The page's ES modules in `explorer/src/` are bundled into `explorer/app.js` by `npm install && npm run build`
(`npm run check:build` fails when it is stale).

## Not advice, and limits
Legal information, not legal advice; check official sources and a licensed attorney before relying on anything here.
Not investment, tax or accounting advice. Not medical advice, diagnosis or treatment; the health data is synthetic or
de-identified public survey data. Only 24 of 291 law flags have the amendment in the statute's own history; the rest rely
on the decision data's amendment year and are marked weaker. Built with Claude Code and Codex under the author's direction;
disclosures in [docs/REFERENCE.md](docs/REFERENCE.md#disclosures-and-limits). MIT license; third-party data keeps its own.
