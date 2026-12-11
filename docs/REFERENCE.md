# Reference

Everything the one-screen README leaves out: the data model, how a flag is derived, the page tour, agents and forks, starting from your own data, the three doors (CLI, MCP, chat), development and disclosures.

## Contents
- [How it uses Relate, in detail](#how-it-uses-relate-in-detail)
- [Data model](#data-model)
- [Ontology at a glance](#ontology-at-a-glance)
- [Three memories, kept apart](#three-memories-kept-apart)
- [Why a flag is believable](#why-a-flag-is-believable)
- [What you can ask](#what-you-can-ask-and-what-happens)
- [Setup without make](#setup-without-make)
- [Where the data lives](#where-the-data-lives)
- [The page](#the-page)
- [Multi-agent development](#multi-agent-and-multi-session-development-leases-forks)
- [Start from scratch](#start-from-scratch-5-steps)
- [One interface, three doors](#one-interface-three-doors)
- [Use it from anywhere](#use-it-from-anywhere)
- [Development](#development)
- [How we prevent hallucinations](#how-we-prevent-hallucinations)
- [Disclosures and limits](#disclosures-and-limits)
- [Feedback on Relate](#feedback-on-relate)

## How it uses Relate, in detail
- **Mode:** single file.
- **Why this mode:** one inspectable file judges can copy, no server, and data stays on the machine. Agents work in forks, so the one-writer limit does not block them.
- **What the graph models:** `(dependent)-[:RESTS_ON]->(support)` plus dated changes (`AMENDS`, `Event`), across law, finance, health and agent work.
- **Single file:** `store/sovctx.rl` (about 30 MB with embeddings). Inspectable, copyable, no server, so data stays on the machine. Cost: one opener at a time; `src/sovctx/db.py` queues and retries.
- **Graph:** 3,023 nodes, 6,344 edges, 20 labels, 5 domains, `prov` on every edge. 606 dated amendment `Event`s chained by `NEXT`; 51 states and 376 counties with Census GEOIDs; 118 statutes aligned to a public authority id.
- **Features used:** Ontology Graph Spec (`ontology/sovctx.ogs.yaml`, needs `RELATE_PREVIEW=ontology`); quantified path patterns with inline `WHERE`; typed `date`/`duration`; `point.distance`; vector and full-text indexes: `sovctx_find` (full-text, then count stale supports, no model needed) and `sovctx_decisions` (vector plus full-text fused by reciprocal rank, joined to later amendments); `shortestPath`; transactions; parameterized Cypher; Relate WASM in the browser; optionally the Relate CLI.
- **Two Relate graphs in the browser tab:** the offline page (`explorer/wasm_template.html`) loads the Relate WASM engine and rebuilds the store with `UNWIND ... CREATE` on open; the rest of the page reads its labels, queries and templates back from `Ui*` nodes seeded into that same graph (`explorer/workspace.js`, `seedUiGraph`). Only the Landscape view starts a second, small `RelateDb`: it holds Landscape's own templates, queries, state and labels as `UiTemplate`, `UiQuery`, `UiState` and `UiLabel` nodes with `BINDS_STATE` and `USES_QUERY` edges. Landscape reads its node and link queries from it, and its Bindings panel answers "which template binds this state key" with Cypher (`explorer/landscape_view.js`, `uiGraph`). If the second graph cannot start, Landscape reads the same definitions from the file.
- **Relate's own MCP server** is optional and needs the CLI (`curl -sSfL https://relatedb.ai/install.sh | bash`). `mcp.json` ships only `sovctx`; `mcp.example.json` adds `relate serve --mcp stdio --read-only --safe` (tool `read_cypher`, parameter `statement`; checked with CLI 1.6.0). See [MCP.md](MCP.md).
- **Serving, optional:** [SERVE.md](SERVE.md) shows Relate's MCP server beside ours (which to use when), the HTTP Query API with a curl example (220 flags), auth and read-only defaults, and an optional `compose.yaml`. [OPERATE.md](OPERATE.md): pinned to Relate 1.6.0, back up with `relate clone` before upgrading, durability modes.
- **Bolt, optional:** `make browse` serves the store read-only over Bolt on 127.0.0.1:7687 (no auth, loopback only) for any Bolt driver, for example the Python `neo4j` driver. Hosted Neo4j Browser was refused in our test, so it is not a judge step.


## Data model
Full reference: [`ontology/schema.cypher`](../ontology/schema.cypher). Properties keep their source field names in snake_case (`decided_d`, `start_d`).
```
(Opinion|Rule|Computation|OrderSet|Claim) -[:RESTS_ON {stale, stale_reason, review}]-> (Statute|Source|Recommendation|Decl)
(Event) -[:AMENDS]-> (Statute)   (Event) -[:OUTDATES {lag_days}]-> (Opinion)   (Event) -[:NEXT]-> (Event)
(Statute) -[:ALIGNED_TO]-> (Authority)   (Statute|Opinion) -[:IN_JURISDICTION]-> (Jurisdiction {geoid, point})
(Disposition) -[:DISPOSES]-> any node    (Lease) / (Fork): agent memory and coordination
```
```cypher
// The event clock for one statute
MATCH (s:Statute {id: 'statute:Tex. Tax Code § 151.052'})<-[:AMENDS]-(e:Event)
RETURN e.id AS event, e.start_d AS effective
ORDER BY effective
```
Cypher style: uppercase keywords, one clause per line, UPPER_SNAKE relationships, parameters instead of string building.

## Ontology at a glance
Counts are from `ontology/schema.cypher` (3,023 nodes). Every node has a string `id` key and a `domain`.

| Node | Means | Key properties |
|---|---|---|
| `Opinion` | a court decision (654) | `decided`, `court`, `holding`, `url` |
| `Statute` | a cited law (1,079) | `canon`, `jur`, `aligned`, `amended_latest` |
| `Rule` | a tax rule (6) | `rate_pct`, `as_of`, `state` |
| `Event` | a dated change, mostly amendments (606) | `at`, `at_start`, `at_end`, `evidence`, `precision` |
| `Disposition` | a reviewer verdict with reason and evidence, written on review (not in the committed store) | `DISPOSES` any node |
| `Jurisdiction` | a state or county with a Census GEOID (428) | `geoid`, `lat`, `lon` |
| `Authority` | a public id a statute is aligned to (118) | `source`, `status` |

| Relationship | Means | Count |
|---|---|---|
| `(dependent)-[:RESTS_ON]->(support)` | the dependent is only as true as its support; carries `stale`, `stale_reason`, `review` | 2,065 opinion to statute, plus rules, health and proofs |
| `(Event)-[:AMENDS]->(Statute)` | a dated change to the support | 606 |
| `(Event)-[:OUTDATES {lag_days}]->(Opinion)` | the change came after the decision, by `lag_days` | 771 |
| `(Event)-[:NEXT]->(Event)` | the order of changes to one statute | 437 |
| `(Statute)-[:ALIGNED_TO]->(Authority)` | the same law under a public id | 118 |
| `(Statute\|Opinion)-[:IN_JURISDICTION]->(Jurisdiction)` | where it applies | 1,731 |

## Three memories, kept apart
| Memory | Question it answers | Lives in | Who writes it |
|---|---|---|---|
| State clock | what is true now? | `RESTS_ON`, `stale` | rules in `reason.py`, not a model |
| Event clock | what happened, and who decided? | `Event`, `Disposition` | sources, then reviewers |
| Agent memory | who is working on what, what was found? | `Lease`, `Fork`, findings in `store/work/` | agents, merged by one reconciler |

Agent memory never edits the other two directly: a finding becomes a `Disposition` only through `merge`.

## Why a flag is believable
`src/sovctx/reason.py` derives each flag by rule, with premises and a strength. What is fixed at build time and what is computed on read:
- **Build time** (the import, `src/sovctx/domains.py`, `src/sovctx/events_geo.py`, `src/sovctx/importer.py`): `RESTS_ON` gets `stale: true` and a `stale_reason` when the support changed after the dependent (law: an amendment dated, or in a year, after the decision; health: a retracted study or a withdrawn or superseded recommendation); a finance rule's `RESTS_ON` gets `review: true` when its statute was amended in the review window before the snapshot; `OUTDATES` edges carry `lag_days`.
- **Read time** (every `agenda` or `why` call from the CLI, chat or MCP; nothing derived is stored): R1 reads each `stale` edge and sets its strength from the amendment's source and lag. R3 reads each `review` edge. R2 runs a quantified path pattern, `(x) (()-[r:RESTS_ON]->()){1,4} (z)`, from every R1/R3 subject back to what rests on it, decaying 0.7 per hop.
- **Where R2 applies:** law's graph is one hop deep (`Opinion` to `Statute`; nothing rests on an `Opinion`), so R2 adds no law flags. It adds 8 health flags (order sets resting on a recommendation whose study was retracted) and 1 finance flag (a computation resting on a rule under review). Check: `sovctx agenda --domain health --mode json` lists 11 R1 and 8 R2 items; `sovctx cypher "MATCH (a)-[:RESTS_ON]->(o:Opinion) RETURN count(*) AS n"` returns 0.

What a person reads: a flag on a decision that interprets the amended statute says "lost footing"; one that only cites it says "re-check: cites the amended statute only" (`why`, `check`, `receipt` and the guided check). Same rule, strength and counts. `why` lists every amendment after the decision, a repeal included, and collapses only the ones before it. `why` on a statute prints its amendments, a repeal, and the flagged decisions resting on it, interpreting ones first.

Two fields in the JSON, so an agent never has to parse words:

| Field | Where | Values | Meaning |
|---|---|---|---|
| `reading` | `why` / `sovctx_why`, each `check` / `sovctx_check` row, `receipt`, each `agenda` item, the page (`data-reading` on the verdict) | `lost-footing`, `re-check`, `review-window`, or `null` | what to tell a person. `re-check`: a decision that only cites the amended statute. `review-window`: only R3 fired (finance). `null`: no rule fires (a statute, or a decision that still stands) |
| `verdict` | `why` / `sovctx_why` | `lost-footing`, `no-derivation` | the rule outcome: `lost-footing` whenever any rule fires, whatever the reading. Kept for the code-mode benchmark and older callers; use `reading` |

`verdict_text` (`why`) and `verdict` (`check` rows, `receipt`) are the same reading in words. A `check` row's `status` is `lost footing`, `re-check`, `still stands`, `several matches`, `not in the graph`, or `amended` for a statute; the counts are `decisions`, `flagged` (`lost_footing` + `re_check`), `still_stands`, `not_in_graph`, `several_matches` and `statutes`, and the CLI's first line prints the same numbers.

Strength: parsed amendment history 1.0, decision-data flag 0.6, review window 0.5, times 0.8 if over 10 years apart.

Flag counts, and why three totals appear: 220 decisions carry 291 law flags, one per stale decision-to-statute edge (`sovctx agenda --domain law`). Without `--domain`, `sovctx agenda` lists 312 derivations in the committed store: 302 R1 (291 law, 11 health), 9 R2, 1 R3. The Overview page's "changed connections" is the 302 stale edges in every domain. 24 law flags are strong evidence: the amendment that postdates the decision is parsed from the statute's own public history (basis `corpus-history`, `docs/measured/20261210-evidence.json`); the other 267 rest on the decision data's amendment year only. Three of the 24 are over 10 years apart and discounted to 0.8. Model verdicts never settle the review queue; only human verdicts do.

## What you can ask, and what happens
| You ask | What happens | Proof you get |
|---|---|---|
| "What should I review first?" | `agenda` ranks flagged decisions, rules and forms by strength | rule, premises, strength |
| "Why is this flagged?" | `why <id>` walks `RESTS_ON` to the amended support | path, amendment date, days later |
| "What rests on this statute?" | `dependents` / blast radius across law and finance | counts and node ids |
| "What did it say on 2015-01-01?" | `as-of <id> <date>` replays the event clock | dated `Event`s |
| "Which law and tax rules share a statute?" | one Cypher over shared `Statute` nodes | Tex. Tax Code § 151.051: 10 decisions, 1 rule |
| "Is this answer grounded?" | no rows means "Ungrounded", never a guess | the Cypher behind every answer |


Count the decision-to-statute links behind the README's "2,065 edges": `sovctx cypher "MATCH (:Opinion)-[r:RESTS_ON]->(:Statute) RETURN count(r) AS links"`.

## Setup without make
Python 3.10+ (tested locally on macOS with 3.15; CI checks 3.13 on Linux and macOS).
```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e .              # relate-db, pyyaml; adds the `sovctx` command
sovctx why opinion:cap:9488519 --mode table   # one flag: rule, path, reason, strength
make app                               # page + chat on http://127.0.0.1:8765, no model needed
```
Or open `explorer/standalone.html` (15 MB, offline; Relate runs as WebAssembly in the tab). Screenshots are in `demo/screens/`.
## Where the data lives

- `store/sovctx.rl`: the committed Relate store (one file, one writer; agents work in forks).
- `corpus/` and `data/`: public sources and extracts the store was built from.
- `packs/`: small public-data packs, loaded into a fresh build (`make app-union`).
- `explorer/standalone.html`: the offline page, with the store inside.

## The page
- **Question box.** On Overview, type a plain question. A rule list stored as graph nodes (`Intent`, `IntentRule`, `Part`) picks the intent, and the answer view is composed from query templates and UI parts, with a Why this view note. Same router as `sovctx_ask` in the harness (136 of 136 questions agree).
- **Ask, Canvas, Review.** Ask holds plain-language questions, templates, the Query editor (editable Cypher), Trace, Guides and, under `make app`, Chat (words plus the Cypher behind every answer). Canvas holds the canvas, Landscape (every node and link on one canvas), Build (compose a page from the page's own parts), the entity graph, a county map and the model. Review holds what to check first with the proof, Radar (amendments by jurisdiction on one clock beside what needs review), Overview, the amendment timeline, space and time with an as-of slider, alignment, paths and agent replay.
- **Chat works without a model.** Rules pick a read-only graph tool. With a local OpenAI-compatible server (Ollama, llama-server) a model calls those tools instead; remote endpoints need `SOVCTX_ALLOW_REMOTE=1`.
- **Guided graph actions:** paths within 4 hops, blast radius, what it rests on, state as of a date, amendment timeline, forecast, vector search plus graph.
- **Agents over MCP** (`mcp.json` after `pip install -e .`, or `mcp.example.json` with absolute paths when your client does not start in the repo; 12 core tools; `SOVCTX_TOOLS=all` lists 65). Writes (`review`, `claim`, `remember`) go to a private fork in `store/work/`, never the committed store.
- **Agent working memory** (`harness/`, additive, not in the default MCP profile): `sovctx_ask` (intent, plan, verified answer), code mode, saved queries, findings and publish under leases. Run `make demo-agents`; details and three measured tables in [`harness/README.md`](../harness/README.md).
- Deploy is optional; the README quick start is all you need.
- **Optional (outside the core app):** plugins and packs in [`docs/PLUGINS.md`](PLUGINS.md); put it online with [`docs/DEPLOY.md`](DEPLOY.md).
- **Optional:** the Relate CLI (`curl -sSfL https://relatedb.ai/install.sh | bash`) adds `relate serve` and the protocols described in [`docs/SERVE.md`](SERVE.md). The page and `pip install` path need nothing else.
- **More data:** `make packs` loads 21 data packs (law, finance, health, geo) plus the meta-model into one scratch store in about 30 s: 61,673 nodes, 136,521 edges. Map of every part: [`docs/MAP.md`](MAP.md).
- **Add your own data:** a CSV and a ten-line mapping import, align citations and flag stale support, dry run first: [`docs/EXTEND.md`](EXTEND.md).

Ask opens with a plain question. Templates, Query and Trace stay in the same flow: follow a source, edit the executed query and inspect its result without losing the original answer. The phone shell keeps full navigation labels in a menu. [See the before/after review](../demo/QUESTION-FLOW.html).

Browser traces work offline and report actual statements, parameters, rows and errors. For separate full native checks, run `python3 -m sovctx.serve --read-only` and open the served page. Recorded examples are labeled recorded; browser runs do not claim that unrun native gates passed.

## Multi-agent and multi-session development (leases, forks)
Agents editing one project collide, redo work and forget decisions. The graph is the shared memory and the referee.
```bash
sovctx plan --agents 3                                     # disjoint units of work in one call
sovctx fork --out /tmp/a1.rl --agent a1                    # private disposable copy of the store
sovctx --db /tmp/a1.rl claim --agent a1 "statute:Tex. Tax Code § 151.052"   # lease; collisions checked within 3 hops
sovctx --db /tmp/a1.rl delta --out a1.delta.json           # only the agent's decisions, leases and notes
sovctx --db store/sovctx.rl merge a1.delta.json            # one reconciler writes; idempotent; disputes stay open
sovctx forecast "statute:Tex. Tax Code § 151.052" --agent me   # chance of another amendment, what would flip
```
**Measured** (`bench/COORD.md`, 20 seeds, 3 scripted agents making seeded picks, no model): uncoordinated agents duplicated 10.85 of 24 root causes; with leases, 0, which is true by construction because a lease refuses a second claim; the record measures the cost, 43.9 claim calls (`docs/measured/20261210-coordination.json`). The forecast is a base-rate model (precision@20 0.45 against a 0.37 base rate). Agents are simulated and cost is counted in tool calls, not tokens. Merge rules: [`docs/FORKS.md`](FORKS.md). Optional, off by default: `sovctx decide` (rules, then an optional local or hosted model; no key is committed) and `tools/improve.py` (SIM-style rounds, arXiv:2611.18856).

## Start from scratch (5 steps)
```bash
sovctx init my.rl                                           # empty store, shared schema, 3 real statutes with their amendments
sovctx --db my.rl import examples/import/decisions.mapping.yaml          # dry run: what would be created, which citations did not match
sovctx --db my.rl import examples/import/decisions.mapping.yaml --apply  # your decisions, aligned to statutes
sovctx --db my.rl --mode table agenda                       # a stale flag, with its rule and strength
sovctx --db my.rl why opinion:synthetic:d2                  # the proof: rule, premises, path, strength
```
Replace the CSV and mapping with your own ([`docs/EXTEND.md`](EXTEND.md)). `sovctx init --seed agents` loads the synthetic two-agent demo graph instead.

## One interface, three doors
CLI, MCP and the Chat tab run the same functions with the same names and arguments (checked: the same ids come back from all three).

| verb | CLI | MCP tool | Chat |
|---|---|---|---|
| what to review first | `agenda` | `sovctx_agenda` | "what should I review first in law?" |
| why was it flagged | `why <id>` | `sovctx_why` | "why was <id> flagged" |
| every citation in a brief | `check FILE` (`-` for stdin) | `sovctx_check` (extra tool) | n/a |
| amendments on a statute | `timeline <id or citation>` | `sovctx_timeline` | "amendments to Tex. Tax Code 151.052" |
| what rests on it | `dependents <id>` / `qpp <id>` | `sovctx_dependents` / `sovctx_qpp` | "blast radius of <id>" |
| state at a date | `as-of <id> <date>` | `sovctx_as_of` | "<citation> as of 2015-01-01" |
| nearby places | `nearby <lat> <lon> --km` | `sovctx_nearby` | guided action |
| any spelling | `resolve <text>` | `sovctx_resolve` | "Tex. Tax Code 151.052" |
| record a verdict | `review <id> <verdict> <reason>` | `sovctx_review` | (not in chat: writes are explicit) |
| every use case | `demo law\|finance\|health\|geo\|agents\|all` | n/a | "Demo" buttons |

`sovctx demo all` runs 28 checks plus the two-agent demo and exits 1 if any fails.

### The chat API (`make app`)
`POST /api/chat` takes a JSON object. The question goes in **`text`** (not `question`; a body with only `question` gets
`400 empty question`). Optional: `history`, earlier turns as `[{"role": "user"|"assistant", "content": "..."}]` (the last
six are passed to a model; the rules ignore them). Instead of `text`, a guided action sends `tool` and `args`, where `tool`
is one of the read tools that `GET /api/chat/status` lists. The reply has `mode` (`router` with no model, `action` for a
guided action, `model` when a local model answered), `answer`, and `steps`, each with the `tool`, `args`, `cypher` and
`rows` behind the answer. The server listens on 127.0.0.1 only, needs `Content-Type: application/json` (else 415) and a body
of at most 64 KiB.
```bash
make app    # in one terminal: page + chat API on http://127.0.0.1:8765
curl -s -X POST http://127.0.0.1:8765/api/chat -H 'Content-Type: application/json' \
  -d '{"text": "what should I review first in law?"}'
curl -s -X POST http://127.0.0.1:8765/api/chat -H 'Content-Type: application/json' \
  -d '{"tool": "sovctx_why", "args": {"id": "opinion:cap:9488519"}}'
curl -s 'http://127.0.0.1:8765/api/trace?question=why%20was%20opinion:cap:9488519%20flagged'   # the answer trace takes question
```

## Use it from anywhere
- **Page:** `explorer/standalone.html` (offline, Relate WASM) or `make app` (page, chat and API on 127.0.0.1).
- **CLI and Python:** `sovctx ...`, or `relate.connect("store/sovctx.rl")` directly.
- **Agents:** MCP (`mcp.json`; Relate's own read-only server is optional, see [MCP.md](MCP.md)); `make demo-agents` for the shared-memory demo.
- **Vercel AI SDK (opt-in):** [`examples/ai-sdk`](../examples/ai-sdk/README.md), four read-only tools (`npm run check` needs no model or key).
- **Neo4j:** `sovctx export-neo4j` (round trip verified on Neo4j 5.26, `demo/neo4j-verify.txt`), and `make browse` for read-only Bolt.
- **Other tools:** json-render specs (`sovctx render`), CSV/JSON import, ontology files in `ontology/` (SKOS, PROV-O, OWL-Time, GeoSPARQL, schema.org mappings).

## Development
`make test` (about 90 seconds), `make lint`, `make bench`, `bash demo/run_demo.sh`. CI runs the full suite on Linux and macOS, then browser checks on Linux. The nightly regression workflow runs without keys or new model calls and keeps scorecards. `make check` also runs guides and question-to-source navigation in the browser. Agent guide: [`AGENTS.md`](../AGENTS.md). Design moves by TRIZ principle (segmentation, prior action, intermediary, dynamics, feedback): [`docs/TRIZ.md`](TRIZ.md).

The browser checks need Playwright, axe-core and Chrome: `npm install --no-save playwright @axe-core/playwright && npx playwright install chromium`. The layout check covers six widths in light and dark and confirms each view actually rendered; it does not prove every interaction. Before/after review: [`demo/RELEASE-REVIEW.md`](../demo/RELEASE-REVIEW.md).

## How we prevent hallucinations

Every answer has a trace: seven gates, the Trust badge rubric, the receipt and ontology checks (`docs/TRACE.md`, MCP `sovctx_trace`).

1. Numbers come from Cypher queries on the graph. A model never fills a number.
2. The page shows the share of returned rows that name graph nodes; this is a source check, not proof that a statement is true. Question answers have buttons that open their sources. The agent Trust badge makes the separate checks below.
3. No rows means no claim. The page shows "Ungrounded" instead of a guess.
4. Model-drafted text is labeled "Drafted by a model. It may be wrong; check it."
5. Every value carries its source and as-of date.
6. Agent findings pass a trust gate first: every number, date and id must appear in a result from the session and match a fresh re-check on the graph (`sovctx_ground`; `sovctx_finding` refuses the rest). On the recorded run the gate refused all 20 findings with made-up numbers and kept all 11 correct ones. A live run with a small local model had all 17 attempts refused and no made-up number published. The gate stops wrong numbers from being recorded; it does not help a small model find the data. That is what saved queries are for.

Keys are optional: `sovctx setup` shows what works with no keys and tests each provider.

## Disclosures and limits
- **AI-assisted development:** built with Claude Code and Codex for research, implementation, tests and independent agent review, under the author's direction. Git history starts 2026-12-08, after the 2026-11-11 start date.
- **Earlier own material:** law decisions and statutes were extracted by the author's earlier pipeline (`data/law/`). Everything else was written for this entry. Health data is invented; no client, patient or lawyer data anywhere.
- **Third party:** Caselaw Access Project (CC0), US Census (public domain), us-atlas (ISC), bge-small-en-v1.5 (MIT), relate-db (Neo4j). Pack sources are attributed in `packs/README.md`.
- **Limits:** the flag does not check whether an amendment touched the cited subsection, so it over-flags compared with a citator. Only 24 of 291 law flags have amendment history. 118 of 1,079 statutes are aligned. Counties exist for TX, CO and CA only. A `.rl` file allows one writer, so agents work in forks. The file-versus-graph bench (13 questions, 2 trials per arm) is small and author-written; the graph used more tool calls.

## Feedback on Relate
One-opener file locking forces a queue wrapper; no first-class fork or merge, so sovctx adds copy, delta and idempotent merge; no native bitemporal validity, so events model it. Ontology Graph Spec and `agent-context` made agent setup much easier.
