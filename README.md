# sovctx

> **Is what you relied on still true? sovctx shows the decisions, rules and forms that rest on something that has since changed, and the path that proves it. Offline, from one Relate file.**

## Judge in 60 seconds

```bash
git clone https://github.com/johnaffolter-quantlink/relate-4jea && cd relate-4jea
python3 -m venv .venv && . .venv/bin/activate && python -m pip install -e .
sovctx why opinion:cap:9488519 --mode table   # one flag: the rule, the path through the graph, the evidence
python3 tools/replay_texas.py                 # change impact you can prove: 11 direct, 12 by traversal, 11 after cutting one edge
make app                                      # then open http://127.0.0.1:8765 (no key, no model)
```
**The one story: change impact you can prove.** Search finds the start, the graph finds everything that relied on it, a reviewer decides. The replay prints `11 / 12 / 11` on a scratch copy of the store (the committed file is never written; a test pins it). Proven in this repo: that replay, the `why` path, the tests. Only claimed in the pitch: time saved for a real reviewer, and any market size.

Pinned to `relate-db==1.6.0` (the version every statement here is linted and tested on).

You will see a 2001 court decision that rests on a Texas statute amended 65 days later, with the Cypher path that proves it. In the app, ask "what rests on C.R.S. 5-12-102" (17 decisions), press Ctrl+K to jump anywhere, and open any answer's nodes on the Canvas. No install? Open `explorer/standalone.html`: Relate runs as WebAssembly in the tab. The store is the committed file `store/sovctx.rl`. Details: [Use case](#use-case), [How it uses Relate](#how-it-uses-relate), [Setup and run](#setup-and-run), [Where the data lives](#where-the-data-lives), [docs/JUDGING.md](docs/JUDGING.md).

Hackathon entry for Relate by Neo4j ("Context, connected"). Not an official Neo4j product. Criteria map: [docs/JUDGING.md](docs/JUDGING.md).

## Quick start (3 steps)
1. `make setup`, then `. .venv/bin/activate` (Python 3.10+; creates an isolated environment and installs `relate-db` and `sovctx`).
2. Open `explorer/standalone.html` in a browser (offline, no server, no key), or run `make app`.
3. `sovctx why opinion:cap:9488519 --mode table` shows one flag with its rule, path and evidence (drop `--mode table` for JSON). `sovctx setup` shows what works with no keys.

## What you can ask, and what happens
| You ask | What happens | Proof you get |
|---|---|---|
| "What should I review first?" | `agenda` ranks flagged decisions, rules and forms by strength | rule, premises, strength |
| "Why is this flagged?" | `why <id>` walks `RESTS_ON` to the amended support | path, amendment date, days later |
| "What rests on this statute?" | `dependents` / blast radius across law and finance | counts and node ids |
| "What did it say on 2015-01-01?" | `as-of <id> <date>` replays the event clock | dated `Event`s |
| "Which law and tax rules share a statute?" | one Cypher over shared `Statute` nodes | Tex. Tax Code § 151.051: 10 decisions, 1 rule |
| "Is this answer grounded?" | no rows means "Ungrounded", never a guess | the Cypher behind every answer |

**Measured (small, author-written, labeled as such):** 220 of 654 decisions flagged; only 24 of 291 law flags have direct amendment history; agents with leases duplicate 0 of 24 root causes versus 10.9 without (20 seeds); code mode 73 calls to 14; SEC non-reliance pack precision 0.85, recall 0.73 against separate labels.

![Overview: the headline count and the graph behind it, decisions resting on a statute amended after them](demo/screens/overview.png)

- **What:** every assertion is linked to what it rests on (`RESTS_ON`). When the support moves, everything above it is flagged, with the path as proof.
- **Why a graph:** a vector search finds cases that mention a statute. It cannot tell you a case rests on something amended three links away, or show you why.
- **Context graph, two clocks:** the state clock says what is true now (`RESTS_ON`, `stale`). The event clock says what happened and who decided: amendment `Event`s, and reviewer `Disposition`s as decision traces (author, reason, evidence).
- **Honest:** of 291 law flags, only 24 have direct amendment history behind them. The rest are marked weaker. "Flagged" means "check this", not "this is wrong".

## Use case
One relationship does the work, `(dependent)-[:RESTS_ON]->(support)`, so law, finance and health share every query. See [`USE-CASES.md`](USE-CASES.md).
- **Law (primary):** which decisions rest on a statute amended after they were decided? 220 of 654 (34%) are flagged; the case data has no amendment signal for California.
- **Finance:** which tax rules rest on which statute? Six rules, one flagged (C.R.S. § 39-26-105). Not tax advice.
- **Health (synthetic):** which order sets rest on a recommendation that rests on a retracted study? Invented guidelines, no patient data.
- **Clinical reasoning (`clinical/`):** the health lens at the point of care.
  - **Rules and proofs:** layered rules over one patient's record cover kidney risk (KDIGO), potassium on an ACE inhibitor or ARB, blood pressure and lipids. They also cover methylation, vitamins, insulin, the HPA, HPT and HPTA axes, prolactin, mood, diet and biophysics (HRV, arterial stiffness). Every conclusion carries a proof that is re-checked, hash-chained and compiled by Lean 4.
  - **Predictions:** agents make sealed point-in-time predictions under open, blind and double-blind arms, then are checked and calibrated.
  - **Real data:** the same rules run on 240 de-identified NHANES 2017–2018 adults.
  - **Explorer:** runs the same Python in the tab, and only after it shows the predicted download, time and cost.
  - See [`clinical/README.md`](clinical/README.md). Four invented patients plus public survey data. Not medical advice, diagnosis or treatment.
- **Proofs and specs:** which paper claims break if this lemma changes?

## How it uses Relate
- **Mode:** single file.
- **Why this mode:** one inspectable file judges can copy, no server, and data stays on the machine. Agents work in forks, so the one-writer limit does not block them.
- **What the graph models:** `(dependent)-[:RESTS_ON]->(support)` plus dated changes (`AMENDS`, `Event`), across law, finance, health and agent work.
- **Single file:** `store/sovctx.rl` (about 30 MB with embeddings). Inspectable, copyable, no server, so data stays on the machine. Cost: one opener at a time; `src/sovctx/db.py` queues and retries.
- **Graph:** 3,023 nodes, 6,344 edges, 20 labels, 5 domains, `prov` on every edge. 606 dated amendment `Event`s chained by `NEXT`; 51 states and 376 counties with Census GEOIDs; 118 statutes aligned to a public authority id.
- **Features used:** Ontology Graph Spec (`ontology/sovctx.ogs.yaml`, needs `RELATE_PREVIEW=ontology`; it does not declare the polymorphic `RESTS_ON`, `IN_JURISDICTION` or `PART_OF`, so those edges are checked by tests and `sovctx` link checks, not by the ontology); quantified path patterns with inline `WHERE`; typed `date`/`duration`; `point.distance`; vector and full-text indexes: `sovctx_find` (full-text, then count stale supports, no model needed) and `sovctx_decisions` (vector plus full-text fused by reciprocal rank, joined to later amendments); `shortestPath`; transactions; parameterized Cypher; Relate WASM in the browser; optionally the Relate CLI.
- **Relate's own MCP server** is optional and needs the CLI (`curl -sSfL https://relatedb.ai/install.sh | bash`). `mcp.json` ships both servers: `sovctx` and `relate serve --mcp stdio --read-only --safe` (tool `read_cypher`, parameter `statement`; checked with CLI 1.6.0).
- **Serving, optional:** [docs/SERVE.md](docs/SERVE.md) shows Relate's MCP server beside ours (which to use when), the HTTP Query API with a curl example (220 flags), auth and read-only defaults, and an optional `compose.yaml`. [docs/OPERATE.md](docs/OPERATE.md): pinned to Relate 1.6.0, back up with `relate clone` before upgrading, durability modes.
- **Bolt, optional:** `make browse` serves the store read-only over Bolt on 127.0.0.1:7687 (no auth, loopback only) for any Bolt driver, for example the Python `neo4j` driver. Hosted Neo4j Browser was refused in our test, so it is not a judge step.

### Data model
Full reference: [`ontology/schema.cypher`](ontology/schema.cypher). Properties keep their source field names in snake_case (`decided_d`, `start_d`).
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

### Ontology at a glance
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

### Three memories, kept apart
| Memory | Question it answers | Lives in | Who writes it |
|---|---|---|---|
| State clock | what is true now? | `RESTS_ON`, `stale` | rules in `reason.py`, not a model |
| Event clock | what happened, and who decided? | `Event`, `Disposition` | sources, then reviewers |
| Agent memory | who is working on what, what was found? | `Lease`, `Fork`, findings in `store/work/` | agents, merged by one reconciler |

Agent memory never edits the other two directly: a finding becomes a `Disposition` only through `merge`.

### Why a flag is believable
`src/sovctx/reason.py` derives each flag by rule, with premises and a strength. R1: the support moved after the dependent. R2: the support of a support moved (up to 4 hops, decay 0.7 per hop). R3: a rule's statute changed inside its review window. Strength: parsed amendment history 1.0, decision-data flag 0.6, review window 0.5, times 0.8 if over 10 years apart. 312 derivations, 21 strong (24 law flags have direct amendment history; three of those are over 10 years old and discounted). Model verdicts never settle the review queue; only human verdicts do.

## Setup and run
Python 3.10+ (tested locally on macOS with 3.15; CI checks 3.13 on Linux and macOS; a fresh clone was also installed and run end to end on Linux with Python 3.13 on 2026-12-10).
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

## What it does
- **Question box.** On Overview, type a plain question. A rule list stored as graph nodes (`Intent`, `IntentRule`, `Part`) picks the intent, and the answer view is composed from query templates and UI parts, with a Why this view note. Same router as `sovctx_ask` in the harness (136 of 136 questions agree).
- **Ask, Review, Explore, Query lab, Chat.** Ask is plain-language questions. Review is what to check first, with the proof. Explore is the spacetime timeline with an as-of slider, a county map, paths and an entity graph. Query lab runs editable Cypher. Chat answers questions in words and shows the Cypher behind every answer.
- **Chat works without a model.** Rules pick a read-only graph tool. With a local OpenAI-compatible server (Ollama, llama-server) a model calls those tools instead; remote endpoints need `SOVCTX_ALLOW_REMOTE=1`.
- **Guided graph actions:** paths within 4 hops, blast radius, what it rests on, state as of a date, amendment timeline, forecast, vector search plus graph.
- **Agents over MCP** (`mcp.json` after `pip install -e .`, or `mcp.example.json` with absolute paths when your client does not start in the repo; 12 core tools; `SOVCTX_TOOLS=all` lists 62). Writes (`review`, `claim`, `remember`) go to a private fork in `store/work/`, never the committed store.
- **Agent working memory** (`harness/`, additive, not in the default MCP profile): `sovctx_ask` (intent, plan, verified answer), code mode, saved queries, findings and publish under leases. Run `make demo-agents`; details and three measured tables in [`harness/README.md`](harness/README.md).
- Deploy is optional; the three steps above are all you need.
- **Optional (outside the core app):** plugins and packs in [`docs/PLUGINS.md`](docs/PLUGINS.md); put it online with [`docs/DEPLOY.md`](docs/DEPLOY.md).
- **Optional:** the Relate CLI (`curl -sSfL https://relatedb.ai/install.sh | bash`) adds `relate serve` and the protocols described in [`docs/SERVE.md`](docs/SERVE.md). The page and `pip install` path need nothing else.
- **More data:** `make packs` loads 22 data packs (law, finance, health, geo) into one scratch store in about 50 s: 61,673 nodes, 136,521 edges. Map of every part: [`docs/MAP.md`](docs/MAP.md).
- **Add your own data:** a CSV and a ten-line mapping import, align citations and flag stale support, dry run first: [`docs/EXTEND.md`](docs/EXTEND.md).

## What was true, and what did the log believe?
Two clocks on every answer. **Valid time** is when something held in the world: an amendment's effective date (`Event.start_d`). **Record time** is when the review log learned it: a verdict's `Disposition.at`. They differ whenever news is late, so "what was true on 1 Feb" and "what did the log believe on 1 Feb" are different questions with different answers. Nothing is deleted; a newer verdict supersedes by being later.
```bash
sovctx init my.rl                                   # three statutes with their amendments
ID="statute:Tex. Tax Code § 151.051"
sovctx --db my.rl review "$ID" needs-info "amendment notice filed" --author agent-a --at 2026-01-05
sovctx --db my.rl review "$ID" confirmed "amended text governs"  --author agent-b --at 2026-02-01
sovctx --db my.rl as-of  "$ID" 2026-01-20           # valid time: what had taken effect by then
sovctx --db my.rl believed "$ID" 2026-01-20         # record time: needs-info (confirmed is learned later)
sovctx --db my.rl believed "$ID" 2026-01-01         # no-verdict, with two verdicts listed as learned later
sovctx --db my.rl belief-trail "$ID"                # every verdict in record order
```
`--at` backdates the record time of a verdict made earlier (an import); by default it is now. Checked by `tests/test_believed_cli.py`. The loaded amendments all carry the corpus load date as their record time, so the shipped store shows the valid-time axis for law and the record-time axis for verdicts; the log has no verdicts until agents write them.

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
Merge follows the practices that make Yjs converge: every write is a new record with a unique id (nothing is edited or deleted), merging the same delta again adds nothing, the order of merges does not change the result, and an edge whose end has not arrived yet is reported and applied by a later merge. `tests/test_merge_converges.py` checks all four over every order of three agents' deltas, and fails when the existence check in `merge` is removed.

**Measured** (`bench/COORD.md`, 20 seeds, 3 simulated agents): uncoordinated agents duplicated 10.85 of 24 root causes; with leases, 0, at a cost of 44 claim calls. The forecast is a base-rate model (precision@20 0.45 against a 0.37 base rate). Agents are simulated and cost is counted in tool calls, not tokens. Merge rules: [`docs/FORKS.md`](docs/FORKS.md). Optional, off by default: `sovctx decide` (rules, then an optional local or hosted model; no key is committed) and `tools/improve.py` (SIM-style rounds, arXiv:2611.18856).

## Start from scratch (5 steps, under 2 minutes)
```bash
sovctx init my.rl                                           # empty store, shared schema, 3 real statutes with their amendments
sovctx --db my.rl import examples/import/decisions.mapping.yaml          # dry run: what would be created, which citations did not match
sovctx --db my.rl import examples/import/decisions.mapping.yaml --apply  # your decisions, aligned to statutes
sovctx --db my.rl --mode table agenda                       # a stale flag, with its rule and strength
sovctx --db my.rl why opinion:synthetic:d2                  # the proof: rule, premises, path, strength
```
Replace the CSV and mapping with your own ([`docs/EXTEND.md`](docs/EXTEND.md)). `sovctx init --seed agents` loads the synthetic two-agent demo graph instead.

## One interface, three doors
CLI, MCP and the Chat tab run the same functions with the same names and arguments (checked: the same ids come back from all three).

| verb | CLI | MCP tool | Chat |
|---|---|---|---|
| what to review first | `agenda` | `sovctx_agenda` | "what should I review first in law?" |
| why was it flagged | `why <id>` | `sovctx_why` | "why was <id> flagged" |
| what rests on it | `dependents <id>` / `qpp <id>` | `sovctx_dependents` / `sovctx_qpp` | "blast radius of <id>" |
| state at a date | `as-of <id> <date>` | `sovctx_as_of` | "<citation> as of 2015-01-01" |
| nearby places | `nearby <lat> <lon> --km` | `sovctx_nearby` | guided action |
| any spelling | `resolve <text>` | `sovctx_resolve` | "Tex. Tax Code 151.052" |
| record a verdict | `review <id> <verdict> <reason>` | `sovctx_review` | (not in chat: writes are explicit) |
| every use case | `demo law\|finance\|health\|geo\|agents\|all` | n/a | "Demo" buttons |

`sovctx demo all` runs 28 checks plus the two-agent demo and exits 1 if any fails.

## Use it from anywhere
- **Page:** `explorer/standalone.html` (offline, Relate WASM) or `make app` (page, chat and API on 127.0.0.1).
- **CLI and Python:** `sovctx ...`, or `relate.connect("store/sovctx.rl")` directly.
- **Agents:** MCP (`mcp.json`), including Relate's own read-only server; `make demo-agents` for the shared-memory demo.
- **Vercel AI SDK (opt-in):** [`examples/ai-sdk`](examples/ai-sdk/README.md), four read-only tools (`npm run check` needs no model or key).
- **Neo4j:** `sovctx export-neo4j` (round trip verified on Neo4j 5.26, `demo/neo4j-verify.txt`), and `make browse` for read-only Bolt.
- **Other tools:** json-render specs (`sovctx render`), CSV/JSON import, ontology files in `ontology/` (SKOS, PROV-O, OWL-Time, GeoSPARQL, schema.org mappings).

## Development
`make test` (about 2 minutes), `make lint`, `make bench`, `bash demo/run_demo.sh`. CI runs the full suite on Linux and macOS, then browser checks on Linux. The nightly regression workflow runs without keys or new model calls and keeps scorecards. `make check` also runs guides and question-to-source navigation in the browser. Agent guide: [`AGENTS.md`](AGENTS.md). Design moves by TRIZ principle (segmentation, prior action, intermediary, dynamics, feedback): [`docs/TRIZ.md`](docs/TRIZ.md).

The browser checks need Playwright, axe-core and Chrome: `npm install --no-save playwright @axe-core/playwright && npx playwright install chromium`. The layout check covers six widths in light and dark and confirms each view actually rendered; it does not prove every interaction. Before/after review: [`demo/RELEASE-REVIEW.md`](demo/RELEASE-REVIEW.md).

## Beyond law: lenses and packs
Optional. The entry is the law flow above; these show the same pattern elsewhere.

### One theme, four lenses
Theme: **what has lost its footing?** One pattern, `(dependent)-[:RESTS_ON]->(support)`, plus a dated change on the support. Each lens stands alone, and they link in one store through the shared model.
```
                  (dependent) -[:RESTS_ON]-> (support) <-[:AMENDS]- (dated change)
   Law                  Finance                  Health                    Agents and code
   decisions, forms     tax rules, filings       papers, variants          claims, work leases
   -> statutes          -> statutes, 8-Ks        -> retractions, ClinVar   -> proofs, forks, verdicts
   \__________________ one store, one upper model, cross-domain links ___________________/
```
Linked end to end: a Texas tax statute carries law decisions and a finance rule at once, so one amendment flags both.
```cypher
MATCH (a)-[:RESTS_ON]->(s:Statute)<-[:RESTS_ON]-(b)
WHERE a.domain = 'law' AND b.domain = 'finance'
RETURN s.id AS statute, count(DISTINCT a) AS law_decisions, count(DISTINCT b) AS finance_rules
ORDER BY law_decisions DESC LIMIT 3   // Tex. Tax Code § 151.051: 10 decisions, 1 rule
```
**Agents are the core.** They read and write this one graph through MCP; it is their shared working memory. Measured, each step useful alone and chainable:

| step | what the graph does for agents | measured |
|---|---|---|
| plan | leases and `plan` keep agents off each other's nodes | duplicate root causes 10.85 of 24, down to 0 (`bench/COORD.md`) |
| act | code mode: one short program over a read-only API instead of many tool calls | 73 calls to 14, input tokens down 72%, same answers (`harness/README.md`) |
| remember | saved queries and findings, reused by intent; publish under leases | agent B: 0 duplicate findings (vs 3), 3 new statutes covered, 0 program tokens written (`make demo-agents`) |

Finance is the independent proof. The 2024 SEC non-reliance pack (8-K Item 4.02, facts resting on filings the issuer later declared unreliable) scored precision 0.85 and recall 0.73 against separate labels (hammerlabs, CC BY 4.0), at filing level (reported by the author; the labeling script is not in this repo, so not reproducible here, see docs/MEASURED.md); the disagreements were not adjudicated.

A second finance pack, `finance-holders-13f` (built from the public SEC Form 13F and Insider Transactions data sets; sources in [pack.json](packs/finance-holders-13f/pack.json); rebuild from sec.gov with `tools/sec_holders_store.py`, which reproduces the committed pack exactly), applies the same pattern to fund holdings: each position `RESTS_ON` its 13F report, and a later 13F-HR/A RESTATEMENT `OUTDATES` it. In 71 restated reports, 2,517 of 8,195 positions changed after filing; one listed 7.0 billion NVIDIA shares that the restatement put at 35.0 million (the shares column held dollars). Checked against the 13D/13G pack: 75 of 76 stakes in the window also appear in the 13F.

### Keep the store on any provider
`sovctx store-push` and `store-restore` keep the single-file store, and an update log of agent deltas, on a folder or any `s3://` provider (S3, R2, GCS, B2, MinIO). The snapshot is stored by its hash and a mismatch is refused. How this lines up with Yjs and Relate's WAL: [docs/OPERATE.md](docs/OPERATE.md#persistence-across-providers-snapshot-plus-update-log). Cloudflare R2 works through its S3-compatible endpoint, and R2's published pricing charges no egress fees (check the current terms). A push stores the object by its hash first and moves the `latest` pointer last, so a failed push never leaves a half-written snapshot as the latest one. Tested against a folder and an in-memory S3 client, not a live account.

## Data packs
Twenty-two packs of public data (retracted papers, SEC non-reliance notices, CFR amendments, court forms, ClinVar reclassifications, geo and shared concepts) share the `RESTS_ON` shape. They load into a separate fresh build, not the committed store, because Relate's applied graph type pins endpoint labels. The offline page holds the committed store; `make app-union` serves the combined build.
```bash
make app-union      # builds /tmp/sovctx-union.rl (about 1 minute), then serves the page and chat over it
```
Counts, licenses and attribution: [`packs/README.md`](packs/README.md).

## Why local matters for legal work
Local models plus an embedded graph mean client material is never sent to a third party, which supports a lawyer's confidentiality duty (ABA Model Rule 1.6; [ABA Formal Opinion 512](https://www.americanbar.org/groups/business_law/resources/business-law-today/2024-october/aba-ethics-opinion-generative-ai-offers-useful-framework/)). Local compute does not create privilege, and lawyers must still check every output. This is not legal advice.

## How we prevent hallucinations

Every answer has a trace: seven gates, the Trust badge rubric, the receipt and ontology checks (`docs/TRACE.md`, MCP `sovctx_trace`).

1. Numbers come from Cypher queries on the graph. A model never fills a number.
2. The page shows the share of returned rows that name graph nodes; this is a source check, not proof that a statement is true. Question answers have buttons that open their sources. The agent Trust badge makes the separate checks below.
3. No rows means no claim. The page shows "Ungrounded" instead of a guess.
4. Model-drafted text is labeled "Drafted by a model. It may be wrong; check it."
5. Every value carries its source and as-of date.
6. Agent findings pass a trust gate first: every number, date and id must appear in a result from the session and match a fresh re-check on the graph (`sovctx_ground`; `sovctx_finding` refuses the rest). On the recorded run the gate refused all 20 findings with made-up numbers and kept all 11 correct ones. A live run with a small local model had all 17 attempts refused and no made-up number published. The gate stops wrong numbers from being recorded; it does not help a small model find the data. That is what saved queries are for.

Keys are optional: `sovctx setup` shows what works with no keys and tests each provider.

## Not advice

- **Legal information, not legal advice.** No attorney-client relationship is formed. Court and statute data may be incomplete or out of date. Check official sources and talk to a licensed attorney before relying on anything here.
- **Not investment, tax or accounting advice.** A finance flag is a reliance and risk signal only, not a prediction of returns. Data comes from public filings and may be incomplete or out of date.
- **Not medical advice, diagnosis or treatment.** Variant classifications change over time. The health lens here is synthetic or educational and not for clinical decisions. Talk to a clinician or genetic counselor.
- Answers or sections drafted by a model are labeled "Drafted by a model. It may be wrong; check it." Every number shows its source and as-of date.

## Disclosures and limits
- **AI-assisted development:** built with Claude Code and Codex for research, implementation, tests and independent agent review, under the author's direction. Git history starts 2026-12-08, after the 2026-11-11 start date.
- **Earlier own material:** law decisions and statutes were extracted by the author's earlier pipeline (`data/law/`). Everything else was written for this entry. Health data is invented; no client, patient or lawyer data anywhere.
- **Third party:** Caselaw Access Project (CC0), US Census (public domain), us-atlas (ISC), bge-small-en-v1.5 (MIT), relate-db (Neo4j). Pack sources are attributed in `packs/README.md`.
- **Limits:** the flag does not check whether an amendment touched the cited subsection, so it over-flags compared with a citator. Only 24 of 291 law flags have amendment history. 118 of 1,079 statutes are aligned. Counties exist for TX, CO and CA only. A `.rl` file allows one writer, so agents work in forks. The file-versus-graph bench (13 questions, 2 trials per arm) is small and author-written; the graph used more tool calls.

## Feedback on Relate
One-opener file locking forces a queue wrapper; no first-class fork or merge, so sovctx adds copy, delta and idempotent merge; no native bitemporal validity, so events model it. Ontology Graph Spec and `agent-context` made agent setup much easier.

## License
MIT. Third-party data keeps its own license.

### One question workspace

Ask opens with a plain question. Templates, Query and Trace stay in the same flow: follow a source, edit the executed query and inspect its result without losing the original answer. The phone shell keeps full navigation labels in a menu. [See the before/after review](demo/QUESTION-FLOW.html).

Browser traces work offline and report actual statements, parameters, rows and errors. For separate full native checks, run `python3 -m sovctx.serve --read-only` and open the served page. Recorded examples are labeled recorded; browser runs do not claim that unrun native gates passed.
