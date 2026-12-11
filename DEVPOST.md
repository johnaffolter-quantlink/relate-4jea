# Devpost text (paste)

**Title:** sovctx: has the law under this decision changed since?

**Tagline:** For lawyers and their research agents: find the decisions you cite that rest on a statute amended after they were decided, with the path that proves it. Offline, from one Relate file.

## Inspiration
A lawyer cites a decision because of what it said about a statute. If the legislature has amended that statute since, the
decision may rest on text that no longer applies. Checking means opening each cited section's amendment history and
comparing dates with the decision, one citation at a time. Search can find decisions that mention a statute; it cannot tell
you that a decision rests on something amended later, or show why. That is a relationship plus a date, which is what a
graph holds.

## What it does
For one user, a tax or appellate lawyer or their research agent, sovctx does one job in three steps:
1. **What to re-read first.** `sovctx agenda --domain law` ranks the decisions whose statute changed after them: decision, statute, the date it changed, days later, strength.
2. **Why, with proof.** `sovctx why <decision>` prints the `RESTS_ON` path, the dated amendment, and the rule that fired.
3. **Keep the check.** `sovctx receipt` freezes what was true when you looked; `sovctx recheck` says "same" or what changed before you file.

The committed store links 654 public-domain decisions to statutes over 2,065 `RESTS_ON` edges; 220 of the 654 (34%) rest on a
statute amended after they were decided. Only 24 of the 291 law flags have the amendment in the statute's own public
history; the rest rest on the decision data's amendment year, and the tool says so. A flag means "check this", not "this
is wrong". The same answers are available in an offline browser page, in a chat that shows the Cypher behind every answer,
and to agents over MCP (12 core tools).

The same check, other examples: tax rules that rest on the same statutes, synthetic health order sets that rest on a
retracted study, a clinical lens (four synthetic patients; NHANES 2017–2018 percentiles from its 5,265-adult reference
population, with the rules run on a sample of 240 of those adults), and 21 public data packs. They are optional.

## What's new here
- **Staleness is a graph property.** `RESTS_ON` plus dated `(:Event)-[:AMENDS]->(:Statute)`; deterministic rules R1, R2 (1 to 4 hops by a quantified path pattern) and R3 derive every flag on read with premises and a strength (`src/sovctx/reason.py`).
- **The whole graph is rebuilt in the browser tab** from one offline HTML file carrying the Relate WASM engine (`explorer/wasm_template.html`).
- **The page keeps its own UI in a second Relate graph**: templates, queries and state as nodes, read back with Cypher (`explorer/landscape_view.js`, `uiGraph`).
- **Agents coordinate through leases stored in the graph**: duplicated root causes fell from 10.85 of 24 to 0 over 20 seeds (`docs/measured/20261210-coordination.json`).
- **Code mode**: 73 to 14 tool calls and 115,942 to 32,992 input tokens (-72%) over 7 tasks, same answers (`docs/measured/20261210-codemode.json`).
- **Deterministic first, models optional and local first**: rules answer by default, a local OpenAI-compatible server is next, and a remote model needs `--allow-remote` (`src/sovctx/agent.py`, `src/sovctx/decide.py`).

## How we built it
Python on embedded Relate (`relate-db` 1.6.0): one file, `store/sovctx.rl`, opened in-process with `relate.connect`
(3,023 nodes, 6,344 edges). Cypher does the reasoning: quantified path patterns, typed dates and durations,
`point.distance`, vector and full-text indexes, parameterized statements and transactions. The browser page uses the
`@relate/relate-wasm` build, so the same Cypher runs in the tab with no server. A small Python MCP server exposes intent-level
tools; agent writes go to private forks and merge back through one reconciler. Spec-first with OpenSpec. The test suite runs
in about 90 seconds (`make test`). Every headline number has a record in `docs/measured/` that `python3 tools/check_measured.py`
checks against the committed store.

## Challenges we ran into
- A `.rl` file allows one opener at a time, so concurrent agents needed a queue (`src/sovctx/db.py`) and forks with an idempotent merge.
- Relate has no native bitemporal validity, so amendments are dated `Event` nodes chained by `NEXT`, and as-of answers replay them.
- Being honest about evidence: most amendment dates come from decision metadata, so strength separates the 24 flags backed by the statute's own history from the rest.

## Accomplishments we're proud of
- One command answers the lawyer's question for every decision in the store, with a proof a person can read.
- The full graph runs offline in a browser tab, and the page's own UI is a second graph it queries.
- In a small with/without-graph benchmark (13 questions, two trials per arm, author-written), graph agents answered 13 of 13 and file-only agents 11 of 13; the graph arm used more tool calls (`bench/README.md`, rescore with `python3 bench/score.py`).

## What we learned
The relationship is the product: once `RESTS_ON` and a dated change are in the graph, law, tax and health share every query.
Deterministic rules with visible premises earn more trust than a model's verdict, so models only propose and never settle a flag.

## What's next
Subsection-level amendment matching (to stop over-flagging against a citator), a larger law corpus, a live reconciler over Bolt,
and tract-level GEOIDs.

## Built with
relate, relate-wasm, python, cypher, mcp, three.js, openspec

**Relate mode:** single embedded file, `store/sovctx.rl`, committed. Local-first suits legal, tax and health settings.

**Not advice:** legal information, not legal advice; not investment, tax or accounting advice; not medical advice, diagnosis or treatment. Verify with official sources and a licensed professional.

**Honest limits:** "amended later" is a signal to re-read, not a finding of bad law; the flag does not check which subsection changed; only 118 of 1,079 statutes align to a public authority id; the benchmark is small and author-written; health patients are synthetic.

**Data sources:** Caselaw Access Project (CC0), US Census, OpenAlex and Crossref (CC0), SEC EDGAR, eCFR, state court forms, ClinVar, ClinGen, UniProt, QuickGO, Rhea and GWAS Catalog (EMBL-EBI terms), FinQA (MIT), hammerlabs labels (CC BY 4.0), ChEBI (CC BY 4.0), NHANES 2017–2018 (public domain). Attribution in `packs/README.md`.

**AI-assisted development:** built with Claude Code and Codex, including independent agent review, under the author's direction. Optional model stages need your own key or a local endpoint; the core flows need none.

**Repo:** https://github.com/johnaffolter-quantlink/relate-4jea (topics `relate`, `relate-neo4j-hackathon`)

**Video:** <2-minute screen recording: John records>

**Status (fill before submit):** repo public? [ ] topics set? [ ] video recorded? [ ]
