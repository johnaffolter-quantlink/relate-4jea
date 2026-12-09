# localguide: architecture

A personal guidance assistant that runs entirely on the user's machine. It answers questions about the user's own records (labs, visit notes, leases, debts, job offers) using local models and an embedded graph database (Relate by Neo4j). Health is the first domain; the same core serves other domains through **domain packs**.

## Design rules

1. **Local only.** Every model endpoint must resolve to loopback (`assert_local`). The embedder runs with `HF_HUB_OFFLINE=1`.
2. **Facts live in the graph, not in vectors.** Numbers, units, dates and reference ranges are `Observation` nodes, each with a `FROM` edge to its source document. Vectors are only for finding passages in free text.
3. **The model never does arithmetic or invents ranges.** Trends are computed in Cypher/Python. Reference ranges come from the printed report.
4. **Every answer is traceable.** Context items carry ids (`obs:12`, `trend:egfr`, `chunk:7`). Numbers in the answer must appear in the context, or the answer is withheld and the raw evidence is shown. Every answer is written to `audit`.
5. **Safety runs before the model.** Red-flag patterns from *all* packs are checked first; a match escalates without calling a model.

## Components

| Component | File | Default | Swappable for |
|---|---|---|---|
| Graph store | `db.py`, `schema.cypher` | Relate 1.6.0 (embedded, one `.rl` file, Cypher, built-in vector index) | Neo4j server (same Cypher) |
| Embedder | `models.py` | EmbeddingGemma 2, 256-d Matryoshka | `HashEmbedder` in tests |
| Generator | `models.py` | MedGemma 2 E4B (health), Gemma 4 E4B (others) via Ollama | `ExtractiveGenerator` (no model) |
| Ingestion | `ingest.py` | lab-line parser, CSV, chunker | add PDF/FHIR parsers |
| Orchestrator | `agent.py` | route → retrieve → generate → verify → audit | |
| Domain packs | `packs/*.yaml` | health, finance, legal, career | any vertical |

## Data model (graph)

```mermaid
graph LR
  S((Subject)) -- HAS_CONCERN {status, since} --> CT[ConcernType]
  CT -- TRACKS --> M[Measure]
  CT -- IN_DOMAIN --> D[Domain]
  M -- IN_DOMAIN --> D
  S -- HAS_OBS --> O[Observation]
  O -- OF --> M
  O -- FROM --> DOC[Document]
  S -- OWNS --> DOC
  C[Chunk + embedding] -- PART_OF --> DOC
  S -- HAS_EVENT --> E[Event]
  S -- ASKED --> A[Answer]
  A -- CITED --> O
  A -- CITED --> C
```

Uniqueness constraints (`schema.cypher`) cover every id, subject names and document hashes. The `chunk_embedding` vector index is filtered on `subject` and `domain` *inside* the index, so one person's search can never rank another person's notes. Each document ingests in one transaction: its chunks and observations commit together or not at all. Every answer is an `Answer` node with `CITED` edges to the exact records it used.

Why a graph: "which of my conditions share a test that is out of range?" is a single traversal.

```cypher
MATCH (:Subject {name:$me})-[:HAS_CONCERN]->(ct)-[:TRACKS]->(m)<-[:OF]-(o:Observation)
WHERE o.value > o.ref_high
WITH m, collect(DISTINCT ct.label) AS conds, max(o.value) AS worst
RETURN m.label, worst, conds ORDER BY size(conds) DESC
```

On the test data, creatinine, potassium and urine albumin/creatinine ratio each come back linked to two conditions.

### Multiple illnesses

`ConcernType -[:TRACKS]-> Measure` is many-to-many. One eGFR result serves both type 2 diabetes and chronic kidney disease. When a person has several active concerns, the context includes `link:` lines naming the measures they share (`GraphStore.shared_measures`). That's where conditions interact: kidney function shaping diabetes care, potassium shaping blood-pressure care. A question naming a condition ("kidney numbers") pulls every measure tracked for it. A broad question ("how am I doing?") pulls every measure for every active concern.

### Multiple industries

A pack is one YAML file: measures (with units and aliases), concern types, the local model to use, a system prompt, red-flag patterns and routing keywords. The graph is domain-neutral: a debt balance is an `Observation`, and a court date is an `Event`. Adding a vertical means adding a file, not a migration.

## Request flow

```
question
  → red-flag check (all packs)          → escalate, no model call
  → route to domain (keywords, aliases, concern words; or explicit --domain)
  → graph context: observations (last 5), computed trends, upcoming events, active concerns, shared-measure links
  → vector context: top-k chunks for this subject and domain
  → local model (per-domain tag) with cited context
  → grounding check: every number in answer ∈ numbers in context
  → Answer node (question, model, outcome) with CITED edges to its evidence
```

## Where it's used, tested and trained

| Situation | Used | Tested by | Trained/tuned on |
|---|---|---|---|
| Lab report ingestion | Every new PDF/text report | `test_ingest`: exact values, ranges, dates from header, unit mismatch rejected, no date ⇒ no row, duplicate no-op | Not trained; parsers are rules. Add a labeled set of real reports to measure extraction accuracy |
| Several conditions at once | "How am I doing?" | `test_multi_illness_context_links_shared_measures`, `test_concern_question_pulls_all_its_measures` | Pack edits only |
| Trends | "Is my A1c improving?" | `test_trend_arithmetic_done_in_code` | n/a |
| Retrieval over notes/leases | Free-text questions | `test_retrieval_eval` recall@3 (hash embedder in CI; real model when `LOCALGUIDE_EMBEDDER_PATH` set) | Fine-tune EmbeddingGemma 2 on your own (question, passage) pairs |
| Routing across verticals | Every question | `test_routing_across_domains` | Replace keywords with a small classifier once you have labeled questions |
| Emergencies and scams | Any question | `test_red_flag_*`: model is never called | Expand patterns from audit logs |
| Hallucinated numbers | Every answer | `test_grounding_*` | Fine-tune the generator on cited answers; track `ungrounded` rate in `audit` |
| Privacy | Every model call | `test_local_only`, `test_subject_isolation` (vector filter runs inside the index) | n/a |
| Store integrity | Every write | `test_store`: unique hashes, transaction rollback, file persistence, vector-dimension guard | n/a |

Run: `PYTHONPATH=. pytest` (89 pass, 1 skipped until real EmbeddingGemma 2 weights are present).

## Agent tools over Relate (`tools.py`)

The agent no longer gets a fixed context block; it calls tools against the graph in a loop (MedGemma 2 / Gemma 4 native tool calling through Ollama on loopback).

| Tool | What it does |
|---|---|
| `get_schema` | Labels, properties, relationship types and indexes (`db.schema.nodeTypeProperties`, `SHOW INDEXES`) |
| `read_cypher` | Agent-written Cypher, only if `conn.classify()` plans it as read-only (`r`), it has `LIMIT` or an aggregate, values come as `$params`, and any `Subject` match binds `$me`. 10 s statement timeout, 100-row cap with `truncated` flag |
| `get_trend` | Results for one measure with the change computed in code |
| `causal_paths` | Every directed path between two factors with its net sign (one Cypher variable-length match) |
| `identify_effect` | Confounders, unobserved confounders, mediators, minimal back-door adjustment sets |
| `what_moves` | Everything downstream of a factor, flagging "mixed" where paths disagree |
| `estimate_effect` | n-of-1 before/after estimate around a dated event, with rival events the DAG says could explain it |
| `analyze_decision` | Expected value, EVPI, minimax regret, dominance, one-way sensitivity; saved as a `Decision` subgraph |

Every call becomes a `ToolCall` node (`NODE KEY (session, seq)`, `HAS_CALL {ts: INTEGER}`) with `TOUCHED` edges to the observations, chunks and factors it returned, and the `Answer` links to its `Session`. That's the relatedb.ai tool-call provenance recipe. Rejected calls are recorded too (`status: rejected`), and the model sees the error. The final answer passes the grounding check against tool outputs, or the raw tool results are shown instead.

## Causal tooling (`causal.py`)

- **The DAG is data.** `factors` and `causal` sections in each pack become `Factor` nodes and `CAUSES {sign, evidence, source}` edges. Measures double as factors. Every edge carries how it was sourced (`textbook-assumption`, `drug-label-assumption`, `trial-assumption`, `definition`) and needs clinician review before use. Cycles are refused on load.
- **Identification.** d-separation on the moralized ancestral graph; back-door criterion; all minimal adjustment sets restricted to *observed* factors. Example from the health pack: for blood pressure → eGFR, the confounders are age and physical activity. Activity is unobserved, so the only valid adjustment set is {age, A1c}.
- **Signed pathways.** Path signs multiply. "What moves if I start an ACE inhibitor?" returns potassium as *mixed*: the direct effect raises it, while the route through better kidney function lowers it.
- **n-of-1 estimates.** With 3 or more results on each side of an event, the estimate is a segmented regression (level change at the event, controlling for the earlier trend). With fewer, it's a difference of means labelled low evidence. Any other event in the window whose factor is an ancestor of the measure is reported as a threat; a test shows a diet change two days after an ACE inhibitor start being flagged.

## Decision tooling (`decision.py`)

The person (or their clinician, lender, recruiter) supplies options, scenarios, probabilities and payoffs; every probability needs a `source`. The module computes expected value, the expected value of perfect information (what resolving the uncertainty is worth), minimax regret, dominated options, and the probability thresholds where the best option flips. Options can name a factor (`ACTS_ON`), and `monitor_plan` lists what the causal graph says to watch after choosing it. It never invents numbers and labels its output "not advice".

## Point-of-care knowledge base (`kb.py`)

An original build of the capabilities published accounts describe for institutional point-of-care resources (concise vetted answers, expert directory, care process models, board governance, urgent-result alerts, a learning portfolio). No third-party content is included; `content/demo_kb.yaml` is labelled DEMO and unreviewed.

| Capability | How it works here |
|---|---|
| Topics and synopses | `Topic` nodes owned by a `Board`, with `Expert -[:EXPERT_FOR]->` links (the expert directory) |
| FAQs | `FAQ -[:ABOUT]-> Topic`, `-[:CITES]-> Reference` |
| Care process models | `CPM -[:HAS_NODE]-> CPMNode -[:NEXT {when}]->`; run against a person's records (`run_cpm`), stopping with the exact missing input; exported as JSON or Mermaid for order sets, decision-support rules and patient education |
| Governance | draft → in_review → approved → retired; the approver must be a board member and not an author of that version; every change is a `Revision`; approved content is locked; `stale()` lists topics past review |
| Point-of-care answers | Hybrid search over *approved* text only; the answer is assembled verbatim from approved FAQs with `[faq:id vN]` citations, or it says nothing covers the question |
| Urgent results | Board-owned `CriticalRule`s checked against observations |
| Learning portfolio and analytics | `VIEWED` / `LEARNED {changed_practice}` edges by clinician role |

Branch conditions and alert rules use a closed rule language (comparisons, `and`/`or`/`not`, and `latest`, `count`, `has`, `score`), parsed with Python's `ast` and rejecting everything else.

## Deterministic decision layers and proofs (`reasoning.py`, `ontology.py`)

**Ontology of ontologies.** `ontology/upper.yaml` is a small upper ontology (continuant/occurrent split, inspired by BFO, our own wording). Every other ontology is an `Ontology` node that `IMPORTS` it: one per domain pack (each measure, condition and factor becomes a subclass of an upper class) plus the core graph mapping, where every node label maps to an upper class and every relationship type has a domain and range. The ontology is stored in the same Relate graph and classifies itself. `Upper.validate()` deterministically checks the live graph: unmapped labels, unmapped relationship types, domain/range violations, and nodes whose labels fall in disjoint classes.

**Layers.** Base facts come from the graph (layer 0). Rules in `ontology/rules.yaml` add layer 1 (classify: eGFR and UACR categories, out-of-range results), layer 2 (synthesize: CKD stage, signals shared by more than one condition) and layer 3 (policy: what to discuss with a clinician). Approved care models compile into layer 4 (`reach(cpm, node)`). The rule base must be stratified and range-restricted, and is evaluated bottom-up to a fixpoint in a fixed order, so the same inputs always give the same conclusions (a test reverses the input order and compares the full proofs).

**Proofs.** Every conclusion carries a proof tree (rule, bindings, premise proofs, arithmetic side-conditions). `check_proof` re-verifies each one from scratch with exact integer arithmetic (values in thousandths) and shares no code with the engine; tests show it rejects altered conclusions, altered inputs and forged base facts. Conclusions are stored as `Conclusion` nodes with the proof JSON, a hash and `DERIVED_FROM` edges to the observations used.

**Determinism of decision points.** Every functional predicate (one eGFR category, one UACR category) and every care-model decision node must have exactly one applicable branch for any input. `check_partition` decides this exactly over the integers; the Lean export states the same facts as theorems.

**Lean 4.** `to_lean` writes a self-contained Lean 4 file: base facts and rules become constructors of an inductive `Derives : Atom → Prop`, each conclusion is a theorem whose proof term is the derivation (guards discharged by `omega`), and each decision point gets `exhaustive_*` and `exclusive_*` theorems proved by `omega`. `Upper.to_lean` writes the class hierarchy with `decide` proofs that every class reaches the root and that disjoint classes share no subclass. No `sorry` or `axiom` is used. **These files have not yet been compiled by Lean:** Lean could not be installed in the build sandbox. `lean_check` runs `lean` when it is on the path and reports `checked: false` otherwise; generated examples are in `examples/proofs/`.

## Tracing (`trace.py`)

Every step the engine takes is a span: ingesting a document or observation (and rejecting one), each governance transition and the checks inside it, each knowledge-base retrieval and answer, each care-model step with the values it read, each rule firing with its guards evaluated, each proof re-check, each determinism check, the Lean export, ontology validation, causal identification, decision analysis, and every agent turn, tool call and grounding check. A span records its parent, start and duration in microseconds, the code location that ran, and what it used and produced as entity ids (`obs:8`, `rule:egfr_g3a`, `fact:ckd_stage(G3a, A2)`, `faq:staging`). Spans nest through `contextvars`, so instrumented code takes no tracer argument and costs nothing when no tracer is active. `Tracer.persist` stores spans in Relate as `Span` nodes with `CHILD_OF` and `USED` edges, and the upper ontology covers them.

`examples/demo.py` runs everything under a tracer in ten named phases. `examples/export_trace.py` turns the run into an entity registry: records, reports, articles, rules, conclusions, answers, source files, project documents and the whiteboard. Each entity carries links in both directions, the spans that touched it, and a record time: the date of the newest observation it rests on. `examples/site/` is the trace explorer that reads it, with these views:

- **Overview:** findings and phases.
- **Trace:** waterfall with filters and zoom.
- **Time:** record time against run time.
- **Lineage:** from report to conclusion to answer.
- **Care model:** the scenario explorer.
- **Sources:** documents, articles, code and UI, with use counts.

## Relate best practices applied

From the official skill (installed from relatedb.ai, SHA-256 verified against `docs-artifacts.json`) and the docs:

- Values always bound as `$parameters`; full-text input reduced to plain words.
- `statement_timeout` on the connection; `LIMIT` on every agent read; row cap with an explicit `truncated` flag.
- `conn.classify()` plans agent statements without executing them; anything but `r` is refused. (The documented `RELATE_SAFE_MODE` was not enforced for the in-process Python client in testing, so the guard is ours.)
- Retry only errors flagged `retryable` (write-write conflicts), in a fresh transaction, with backoff; everything else is a hard error.
- Each document is one transaction; schema is idempotent `IF NOT EXISTS`; uniqueness and node-key constraints instead of application checks.
- Vector index declares filterable properties (`WITH [c.subject, c.domain]`) so filters apply before `LIMIT`; hybrid recall fuses vector and full-text ranks with RRF (k = 60), per the cookbook.
- One writer per `.rl` file; back up with `relate clone` or a checkpoint plus copy before upgrades or destructive changes.

## Relate limits that shape this design

From Relate's own limitations page (v1.6.0):

- **No encryption at rest.** Put the `.rl` file on an encrypted disk (FileVault, BitLocker, LUKS).
- **The whole graph lives in memory.** That's fine for one person's records; it's not a multi-tenant server.
- **One writer process at a time.** A `.rl` file can't be opened, even read-only, while a writer holds it. The CLI opens, writes and closes.
- **Use the default `full` durability mode.** The faster modes can silently lose acknowledged writes.
- **Stores migrate forward only.** `relate-db` is pinned in `pyproject.toml`; back up the `.rl` file before upgrading.
- **A young project.** It's listed as an experimental Neo4j Labs project, and no current openCypher TCK pass count is published.
- **`relate serve` has no TLS and one shared credential.** It binds to 127.0.0.1 by default; never pass another `--host`.

## Not yet verified (check before relying on it)

- **Lean files not yet compiled.** Run `lean examples/proofs/decision_pat.lean` and `lean examples/proofs/UpperOntology.lean` with Lean 4 (core only, no Mathlib). The Python checker has verified every derivation and partition, but the Lean kernel has not.
- **Knowledge content is DEMO only.** The KDIGO category cut points in `rules.yaml` and `demo_kb.yaml` follow the published guideline but have not been clinically reviewed.

- **Model tags.** `medgemma2-e4b` and `gemma4-e4b` are placeholders for whatever tags you serve locally. Override them per domain with `LOCALGUIDE_MODEL_<DOMAIN>`.
- **EmbeddingGemma 2 query prefix.** The code uses the v1-style `task: search result | query:` prefix and the `title: … | text: …` document format. Confirm both against the v2 model card.
- **Codes.** Confirm the LOINC and ICD-10 codes in `health.yaml` against current code sets before any clinical use.
- **MedGemma 2 license terms.** Earlier MedGemma versions used Google's Health AI Developer Foundations terms, not Apache. EmbeddingGemma 2 is Apache 2.0.
- **Regulatory framing.** Keep the product to "organize and explain your records". Interpreting results or suggesting diagnoses moves it toward software-as-a-medical-device territory.
- **No clinical validation.** The red-flag patterns and system prompts are starting points, not reviewed clinical content.

## Next steps

1. PDF ingestion (pdfplumber) and FHIR/C-CDA import for patient-portal exports.
2. Expose the store through `relate serve --mcp --read-only` so MedGemma 2 can run read-only Cypher itself.
3. Agent reads are scoped by the `$me` rule only when they touch `Subject`; a household store with several people needs per-subject namespaces or a subject property on every record.
4. Replace pack causal assumptions with clinician-reviewed edges, and record the reviewer on each edge.
5. Encrypt at rest at the filesystem level until Relate offers native encryption.
6. Build a labeled evaluation set from real, consented reports, and track extraction F1, recall@k and ungrounded rate per release.

## Live engine
`localguide/live.py` is pure Python (no Relate, YAML or subprocess imports at load time). `reasoning.base_facts` on the graph and the browser both call `live.facts_from_records`, so CPython and Pyodide derive the same facts, proofs and ledger head. Rule base v0.2.0 adds KDIGO G×A risk (18 rules), eGFR/UACR change, 3-reading home BP average, A1c, LDL and potassium-with-ACE/ARB rules, each with a plain-language `explain` template and a flag title/verdict.
