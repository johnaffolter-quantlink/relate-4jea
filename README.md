# sovctx

> **sovctx finds the court decisions, tax rules and orders that rest on something that has since changed, and proves it, offline, from one Relate file.**

- **What:** every assertion is linked to what it rests on (`RESTS_ON`). When the support moves, everything above it is flagged.
- **How:** a Relate graph of real public law (654 decisions, 1,079 statutes, 606 dated amendments), a small rule set that derives each flag with its path as proof, and the same graph for agents over MCP.
- **Why a graph:** a vector search finds cases that mention a statute. It cannot tell you a case rests on something amended three links away, or show you why.
- **Context graph, two clocks:** the state clock is what the graph says is true now (`RESTS_ON`, `stale`); the event clock is what happened and who decided (amendment `Event`s, reviewer `Disposition`s as decision traces with author, reason and evidence).
- **Honest:** of 291 law flags, only 24 have direct amendment history. The rest are marked weaker.

**Try it in one step:** open `explorer/standalone.html` (15 MB, offline). Or `pip install -e . && sovctx why opinion:cap:9488519`. Add your own data: [`docs/EXTEND.md`](docs/EXTEND.md).

**In the page:** Relate runs as WebAssembly in the tab. Four screens: **Ask** (plain-language questions), **Review** (what to check first, with the proof), **Explore** (spacetime timeline with as-of dates and a county map, plus entity graph) and **Query lab** (editable Cypher, run by Relate in the tab). Screenshots: `demo/`.

## Use case
Anyone who relies on a source needs to know when the source moves. A paralegal citing a case, a bookkeeper using a tax rule, a clinician using an order set.
- **Law (primary):** which decisions rest on a statute that was amended after they were decided? Which others rest on the same statute? 220 of 654 decisions (34%) are flagged. The case data has no amendment signal for California, so none are flagged there.
- **Finance:** which tax rules rest on which statute, and which decisions rest on the same one? Six rules; one is flagged (Colorado filing rule, C.R.S. § 39-26-105, two amendments in 24 months). Not tax advice.
- **Health (synthetic data only):** which order sets rest on a recommendation that rests on a retracted study? Invented guidelines, no patient data.
- **Proofs and specs:** which paper claims break if this lemma changes?

One relationship does the work: `(dependent)-[:RESTS_ON]->(support)`. Law, finance and health share it, so one set of queries serves all. Domain alignment: [`USE-CASES.md`](USE-CASES.md).

## Why a graph, and what the proof looks like
A vector search finds the cases that mention a statute. It cannot tell you that a case rests on a statute that was amended three hops up the chain. The reasoner (`src/sovctx/reason.py`) derives each flag with a rule, premises and a strength:
- **R1 stale-support:** the support moved after the dependent.
- **R2 inherited:** the support of a support moved (quantified path pattern, up to 4 hops, decay 0.7 per hop).
- **R3 review-window:** a rule's statute was amended inside the review window.
- **Strength is honest.** Amendment history parsed from the corpus: 1.0. Decision-data flag only: 0.6. Review window: 0.5. Over 10 years between decision and amendment: times 0.8. 314 derivations, 21 strong.
- Every flag opens to its Cypher, its path through the graph and the source text. Model verdicts never settle the review queue; only human verdicts do, and disputed ones stay open.

Context layers, labelled in the page: stable (statutes, amendment events), working (a fork's notes, leases and verdicts), ephemeral (the current query).

## How it uses Relate
- **Mode:** single file, `store/sovctx.rl` (committed, about 32 MB with embeddings). One file is inspectable, copyable and needs no server, which fits legal, tax and health settings where data should not leave the machine. Cost: one opener at a time (`src/sovctx/db.py` queues and retries).
- **Graph:** 3,023 nodes, 6,344 edges, 20 labels, 5 domains. Every edge has a `prov` property. Heuristic edges are labelled (`name-match`, `text-mention`). The schema is declared as a Relate **Ontology Graph Spec** (`ontology/sovctx.ogs.yaml`, applied to the store with `tools/make_ontology.py --apply`; needs `RELATE_PREVIEW=ontology`); constraints reject nodes without ids.
- **Event knowledge graph:** 606 amendment `Event` nodes with ISO dates and precision, chained by `NEXT`, reaching decisions by `OUTDATES`. Geography: 51 states and 376 counties with Census GEOIDs and points. 118 statutes aligned to a public authority id; the rest are keyed and reported as unaligned.
- **Relate features used:** quantified path patterns with inline `WHERE`; typed `date`/`duration` and `point.distance`; native vector index (384-d bge-small) combined with traversal in one statement; `shortestPath`; transactions with rollback; parameterised Cypher; `EXPLAIN` via the CLI (`relate --database store/sovctx.rl --read-only "EXPLAIN ..."`; the WASM build executes it instead of returning a plan); **Relate WASM** in the browser; **`relate serve --mcp stdio --read-only`** against the same file (second entry in `mcp.json`); `relate pull`/`push` against Neo4j (see below); the Relate CLI in read-only mode.

### Schema at a glance
```
(Opinion|Rule|Computation|OrderSet|Claim) -[:RESTS_ON {stale, stale_reason, review}]-> (Statute|Source|Recommendation|Decl)
(Recommendation) -[:RESTS_ON]-> (Study)        (Decl) -[:USES]-> (Decl)
(Event {start_d, source}) -[:AMENDS]-> (Statute)   (Event) -[:OUTDATES {lag_days}]-> (Opinion)   (Event) -[:NEXT]-> (Event)
(Statute) -[:ALIGNED_TO]-> (Authority)         (Statute|Opinion) -[:IN_JURISDICTION]-> (Jurisdiction {geoid, point})
(Disposition) -[:DISPOSES]-> any node          (Lease) / (Fork)                    agent memory and coordination
```
Example queries (run with `sovctx --mode table cypher "<query>"`, or paste into the page's Query lab):
```cypher
// What do the most decisions rest on?
MATCH (o:Opinion)-[:RESTS_ON]->(s:Statute) RETURN s.id AS statute, count(o) AS decisions ORDER BY decisions DESC LIMIT 5
// The event clock for one statute
MATCH (s:Statute {id: 'statute:Tex. Tax Code § 151.052'})<-[:AMENDS]-(e:Event) RETURN e.id AS event, e.start_d AS effective ORDER BY effective
// Edge types and counts
MATCH ()-[r]->() RETURN type(r) AS rel, count(*) AS n ORDER BY n DESC
```
Properties keep the source field names (`decided_d`, `start_d`), not camelCase.

## Agents: a private Relate copy each, Neo4j as the shared layer
This follows the pattern Neo4j describes for agent teams: each agent works in its own disposable Relate copy, and Neo4j holds the shared, access-controlled layer.
```bash
sovctx plan --agents 3                      # split the review queue; root causes shared by flags go to one agent
sovctx fork --out /tmp/a1.rl --agent a1     # private copy of the store
sovctx --db /tmp/a1.rl claim --agent a1 "statute:Tex. Tax Code § 151.052"   # lease; collisions checked over RESTS_ON/USES within 3 hops
sovctx --db /tmp/a1.rl review opinion:cap:9488519 confirmed "checked the amendment text"
sovctx --db /tmp/a1.rl delta --out a1.delta.json            # only decisions, leases, notes and improvement rounds
sovctx --db store/sovctx.rl merge a1.delta.json             # one reconciler writes; idempotent; disputes reported
sovctx delta-cypher --out a1.cypher a1.delta.json           # MERGE-by-id script for the shared Neo4j layer; review, then run
```
Merge semantics are in [`docs/FORKS.md`](docs/FORKS.md). Agents propose; a person or one reconciler approves what reaches the shared layer. Agent verdicts from a model are stored with `author: model:...` and never count as labels.

Also in the repo, off by default: `tools/improve.py` (retunes strengths from human verdicts after at least 20 labels, records each round as `Problem`/`Edit`/`Prediction`/`Observation` nodes after the SIM paper, arXiv:2611.18856) and `sovctx decide` (rules first, then an optional local or hosted model; needs your own key, none is committed).

## Add your own data and connect other systems
A CSV plus a ten-line mapping file imports, aligns citations to statutes, flags stale support and shows the proof, with a dry run first. Mapping format, sync, MCP, HTTP and json-render hooks: [`docs/EXTEND.md`](docs/EXTEND.md).

## Multi-agent and multi-session development
Several agents (or several sessions of one agent) editing the same project collide, redo each other's work, and forget each other's decisions. The graph is the shared memory and the referee:
- **Collision prevention:** `claim` takes a lease on a node and refuses when another agent holds one that touches it (same node, depends-on, depended-on-by within 3 hops, or a shared dependent). `plan` splits the queue into disjoint units in one call. Leases expire (default 60 min), so a crashed agent does not block anyone.
- **Shared decision memory:** every verdict is a `Disposition` node (decision trace: author, verdict, reason, time) that the next session reads with `why` before re-deriving anything. Model verdicts never settle an item; disputed human verdicts stay open.
- **Forecast before you edit:** `sovctx forecast <provision> --agent me` returns the chance it is amended again, what would flip to stale, and lease collisions.
- **Measured** (`bench/COORD.md`, 20 seeds, 3 simulated agents, 8 tasks each): uncoordinated agents duplicated 10.9 of 24 root causes and touched 62 decisions twice; with leases both were 0, at a cost of 44 claim calls (20 refused). `plan` reached 0 with one call but covered fewer decisions. The forecast is a base-rate model: precision@20 0.45 against a 0.37 base rate. Agents are simulated and cost is counted in tool calls, not tokens; the earlier file-versus-graph bench found the graph used more calls per question.

## Setup and run
Python 3.10+ (tested 3.13). From the repo root:
```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e .            # relate-db, pyyaml; adds the `sovctx` command
sovctx --mode table agenda --domain law --limit 10     # what to review first, by strength
sovctx why opinion:cap:9488519                         # rule, premises, strength, evidence, prior verdicts
```
`pip install relate-db` gives the Python library only. The `relate` command line is optional: `curl -sSfL https://relatedb.ai/install.sh | bash` (Windows: `irm https://relatedb.ai/install.ps1 | iex`). Everything here works without it. The CLI opens the store with `relate --database store/sovctx.rl --read-only "<Cypher>"`.
More, all on the committed store:
```bash
sovctx --mode table at-risk --domain law
sovctx --mode table dependents "statute:Tex. Tax Code § 151.051"   # law and finance rest on it
sovctx --mode table timeline "Colorado Revised Statutes 39-26-105"
sovctx --mode table as-of "statute:C.R.S. § 14-10-115" 2010-01-01
sovctx --mode table qpp "statute:Tex. Tax Code § 151.051"
sovctx --mode table nearby 30.2672 -97.7431 --km 60
sovctx audit                                    # five consistency checks on the graph
sovctx render brief                             # json-render spec for the review brief
python3 -m sovctx.serve                                        # local page + API on 127.0.0.1 (Host/Origin guarded)
sovctx export-neo4j --out neo4j-export.cypher   # round trip verified on Neo4j 5.26 (demo/neo4j-verify.txt)
bash demo/run_demo.sh                                          # full demo on a scratch copy
python3 -m pytest -q tests                                     # 77 tests, about 8 min
python3 bench/coord_bench.py --seeds 20                        # multi-agent collision benchmark (or `make bench`)
```
- **Semantic search:** `pip install fastembed` (downloads BAAI/bge-small-en-v1.5 once). Without it, search says so and everything else works. Rebuild the store: `sovctx build` (about 4 min; `SOVCTX_EMBED=hash` for a fast build).
- **Relate CLI, read-only:** `relate --database store/sovctx.rl --read-only "MATCH (n) RETURN count(n)"`.
- **Neo4j:** `relate push --dry-run` previews a push of the store to Neo4j or Aura (needs your instance). The Cypher export path above is tested on Neo4j 5.26.

## MCP for agents
Copy `mcp.json` into your client (Claude Desktop, Cursor, Claude Code). The `sovctx` server reads by default; its few write tools (`review`, `claim`, `remember`) are marked as non-read-only and write to a fork.
- Optional, needs the Relate CLI: Relate's own server, `relate serve --mcp stdio --database store/sovctx.rl --read-only` (tool `read_cypher`; checked with a real handshake against this store with CLI 1.6.0; the Relate README also documents `--mcp <port>`). Add it to your client config yourself; `mcp.json` ships only `sovctx`.
- `sovctx`: 12 core intent-level tools by default (`sovctx_schema` first, then `sovctx_agenda`, `sovctx_why`, `sovctx_forecast`, ...); set `SOVCTX_TOOLS=all` for all 45. Writes (`review`, `claim`, `remember`) are explicit tools and go to a fork, not the shared store. Example call: `{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"sovctx_at_risk","arguments":{"domain":"law"}}}`.
- Agent instructions for coding agents: `skill/SKILL.md`.

## Data packs
Seven small packs of real public data (retracted papers, SEC non-reliance notices, CFR amendments, court forms, ClinVar reclassifications) share the same `RESTS_ON` shape and load with one command; every pack's demo query runs in Relate. Counts, licences and attribution: [`packs/README.md`](packs/README.md).

## Design moves (TRIZ inventive principles)
| Principle | Move in sovctx |
|---|---|
| 1 Segmentation | one private Relate copy per agent, merged through one reconciler |
| 10 Prior action | `forecast` and `plan` before any edit; leases taken before work starts |
| 24 Intermediary | the lease graph sits between agents so they never negotiate directly |
| 15 Dynamics | the as-of slider: the same graph at any date |
| 23 Feedback | reviewer verdicts feed back into what the agenda shows first |

## Why local matters for legal work
Local models plus an embedded graph mean client material is never sent to a third party, which supports a lawyer's confidentiality duty (ABA Model Rule 1.6; [ABA Formal Opinion 512](https://www.americanbar.org/groups/business_law/resources/business-law-today/2024-october/aba-ethics-opinion-generative-ai-offers-useful-framework/) on generative AI tools). Local compute does not create privilege: privilege depends on a lawyer-client relationship, so a self-help user has none to protect. Lawyers still owe competence and must check every output. This is not legal advice.

## Disclosures
- **AI-assisted development:** built with Claude Code (Sonnet 5.5) and subagents for research, tests and review. The author directed the design, chose the use case and reviews every claim in this README. Git history starts 2026-12-08, after the 2026-11-11 start date.
- **Earlier own material:** the law decisions and statutes were extracted with an earlier pipeline by the author (output committed under `data/law/`). Everything else was written for this entry; the proof sources in `corpus/` are small demo files written for it.
- **Third-party data and software:** Caselaw Access Project decisions (CC0), US Census GEOIDs and county boundaries (public domain), us-atlas (ISC), BAAI/bge-small-en-v1.5 (MIT), relate-db (Neo4j). Details: `data/README.md`. Optional data packs in `packs/` add OpenAlex and Crossref (CC0), SEC EDGAR, eCFR, state court forms, ClinVar and ClinGen, FinQA (MIT), hammerlabs labels (CC BY 4.0) and ChEBI (CC BY 4.0); attribution in `packs/README.md`.
- **Synthetic data:** all health data is invented. No client, patient or lawyer data anywhere.

## Where the data lives
Persistent store: `store/sovctx.rl`. Sources: `data/` and `corpus/`. Sample output: `demo/e2e-run.txt`, `demo/demo-output.txt`. Specs: `openspec/changes/`. Ontology: `ontology/` (Graph Spec, JSON-LD, SKOS mappings to ELI, PROV-O, OWL-Time, GeoSPARQL, schema.org). With and without the graph: `bench/README.md`.

## Limits
- "Flagged" means the statute was amended after the decision. It does not mean the decision is wrong, and it is not legal advice. The flag does not check whether the amendment touched the cited subsection, so it over-flags compared with a citator. The law sample is a seeded random sample, so 34% is the rate in this sample.
- Only 24 of 291 law flags have amendment history behind them. The rest come from the decision data alone and carry lower strength.
- Health data is synthetic. Lean `USES` edges come from identifier matching.
- A `.rl` file allows one writer; agents work in forks and merge through one reconciler. This is not concurrent isolation.
- Benchmark (`bench/`): 13 questions, 2 trials per arm, truth computed from raw files; graph 13/13 twice, files 11/13 twice, graph used more tool calls. Small, written by the author.
- Amendment events are regex-parsed from legislature history notes (each keeps its evidence text). 118 of 1,079 statutes are aligned to the public corpus. Counties exist for TX, CO and CA only.
- The in-browser page omits vectors.

## Feedback on Relate
Friction found while building, for the Relate team: one-opener file locking forces a queue wrapper; no first-class fork or merge, so sovctx adds them as copy, delta and idempotent merge in Python; temporal types work well but there is no native bitemporal validity, so events model it. Ontology Graph Spec and `agent-context` made agent setup much easier.
