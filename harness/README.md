# sovctx harness: agents that use the graph as working memory

One theme: **agents query the graph as context, remember what worked, and share it.** Each step below is useful alone and they chain end to end.

| step | tool | what it does | separate use case |
|---|---|---|---|
| 1. ask | `sovctx_ask` | question -> one intent from a closed catalogue + slots -> plan -> answer -> **verify** the answer covers the intent (required fields, ids exist, staleness stated). Declines advice, asks back when a slot is missing. | chat panel, reviewer Q&A |
| 2. plan in code | `sovctx_api`, `sovctx_run` | code mode: a short Python program over a typed read-only API `g` replaces many tool calls; only the result enters context. | bulk checks, reports |
| 3. remember | `sovctx_run(save_as=...)`, `sovctx_queries` | the program is saved as a `Query` (intent, description, parameter names, nodes touched, last result). Later agents find it by intent or words and run it by id with new `params`. Same params on the same facts = cache hit. | query cache, few-shot memory |
| 4. record | `sovctx_finding`, `sovctx_context` | what an agent learned goes on the node as a `Finding`, in its private fork. Before working, an agent reads who covered or holds a node. | handoffs between people and agents |
| 5. share | `sovctx_publish` | merges the fork's findings and queries into the shared store, holding a lease on every node written about; nodes another agent holds are refused and named. | multi-agent teams |

Output follows Relate 1.6's agent contract (relatedb.ai/docs/guides/agents/drive-relate-from-an-agent): envelope `columns, columnTypes, rows, truncated, rowCap, notifications, timings`; errors `{"error": {code, exit_code, kind, message, retryable, hint}}` with Relate's code/exit pairs; 100-row cap reported in-band; per-call `timeout_s`; values passed as `params`, never spliced into code. Code runs in a `python3 -I` child with CPU/memory/wall limits, an AST allowlist (no imports, dunders, `format`, `eval`), and the store opened with `relate.connect(read_only=True)`, so the engine itself refuses writes. For the engine CLI contract, agents run `relate agent-context`.

## Measured (bench/results/)

**Code mode vs tool calls** (7 tasks, scripted agents, answers equal on all 7, cl100k tokens, no prompt caching):

| | tool calling (12-tool core) | code mode (7-tool profile) |
|---|---|---|
| tool calls | 73 | 14 |
| tokens of tool results read | 65,912 | 2,339 |
| cumulative input tokens | 115,942 | 32,992 (-72%) |

Code mode loses on a single lookup (T1: -47%), matching published findings that direct tools win for one-step questions. Keep both.
Measured before the agent-steps tool stopped shadowing `sovctx_timeline` (it is now `sovctx_steps`) and before timeline rows gained a
`repeal` field; not re-measured since, so today's tool-mode token counts may differ slightly ([docs/MEASURED.md](../docs/MEASURED.md)).

**Intent alignment** (shipped chat router = before):

| question set | router intent acc. | intent catalogue | complete answers (router / new) |
|---|---|---|---|
| blind set 1, 48 q, first run | 31% | 75% | 10% / 74% |
| blind set 2, 48 q, first run | 23% | 75% | 10% / 71% |
| author set, 40 q | 35% | 100% | 6% / 100% |

Blind sets were written by a separate model from intent definitions and entity names only. After the first runs, misses were fixed (both sets now 100%, no longer held out). Verifier: 100% of 156 corrupted answers caught (dropped staleness, off-target entity, fake id, dropped field), 0 false alarms.

**Two agents, one graph** (`bench/two_agent_demo.py`): agent A writes and saves a query, records 3 findings, publishes under leases, and keeps working on a 4th statute. Agent B starts from a blank prompt:

| agent B | no memory | query memory + context |
|---|---|---|
| tool calls | 7 | 6 |
| program tokens written | 126 | 0 (reused A's query, cache hit) |
| duplicate findings in shared store | 3 | 0 |
| work refused at publish (lease) | 1 | 0 |
| new statutes covered | 0 | 3 |

Total tokens are about equal (11.2K vs 11.6K); all of B's work is new instead of none.

**Live run, model-driven** (`live/`, finance data alignment, Qwen2.5-3B-Instruct Q4 on 4 CPU cores via llama.cpp, loopback; 3 seeds; 2 agents x 3 filings):

| mean ± sd over 3 seeds | no leases, no memory | leases + query memory + coverage |
|---|---|---|
| findings matching ground truth (filer + facts lost) | 0.0 ± 0.0 | 2.67 ± 0.58 |
| duplicate filings in shared store | 2.33 ± 1.15 | 0.0 ± 0.0 |
| findings recorded with no successful read (invented) | 6.67 ± 2.08 | 0.0 ± 0.0 |
| Cypher written / failed | 8.33 / 6.67 | 0 / 0 (saved query reused 4x) |
| lease refusals / publish refusals (collisions stopped) | 0 / 0 | 1.0 / 2.67 |
| input tokens | 43,418 ± 14,217 | 39,880 ± 270 |

Each agent was asked for 3 filings; with coordination the pair delivered 2.67 correct findings, without it none (the 3B model could not write
valid Cypher for this dialect and invented numbers). The memory condition starts with one saved alignment query from an earlier session; the
baseline starts with none, so part of the gap is memory carried across sessions, which is the point, but it is not leases alone. Small
model, CPU, 3 seeds: treat as a demonstration, not a benchmark. Replay: `bash live/demo_live.sh` (live with ANTHROPIC_API_KEY, a loopback
SOVCTX_LLM_URL or SOVCTX_GGUF; otherwise replays `live/runs/qwen3b-cpu/replay.jsonl`); `live/runs/qwen3b-cpu/frames.json` is the page's
animation data (agent, event, target per step). Output is a reliance and risk signal, never a return claim.

**Trust badge (stops made-up numbers)** (`src/sovharness/grounding.py`, `verifiers.py`). Every number, date, company
and node id in model text is checked three ways the model cannot talk past: it must appear in a result a tool returned
this session (the ledger), a deterministic re-run of the canonical query for that fact must agree, and the fact's
relationship path must exist in the store's schema with the subject of the right type (FIBO-aligned for finance).
Geo (GEOIDs, distances), health (ClinVar class at a date, risk, disclaimer) and the Cypher guard (rows from invented
schema are not evidence) plug into the same score. Trust badge = 0.4 support + 0.2 ontology + 0.2 reproduced + 0.2 fresh,
always shown with its parts and a why-trust path; a finding is written only if every claim is grounded and the score is
>= 0.8 (citation or abstain). The definition is machine-checked.

| recorded live run, re-scored offline (`live/ground_replay.py`) | baseline | coord |
|---|---|---|
| findings / correct | 20 / 0 | 11 / 11 |
| numbers and dates not grounded | 48 of 48 (43 contradicted by the graph) | 0 of 29 |
| gate: refused / kept | 20 / 0 | 0 / 11 |
| planted single errors on the correct findings refused | | 64 / 66 (misses: "Exhibit 22", an exhibit name, not a count) |

Live, same model and seeds, gate on, no leases or memory (`live/runs/qwen3b-cpu-grounded`): 17 finding attempts over
3 seeds, all refused, 0 made-up numbers reached the shared store (baseline without the gate published 6.67 per seed).
The gate did not make the 3B model find the data (it still wrote failing Cypher, 14.67 errors per seed); it stopped it
from publishing guesses. With saved queries (coord) the same gate keeps every correct finding (offline re-score, 11/11).

Surfaces: `python3 -m sovharness.grounding --db S --subject ID --text "..."` (exit 3 on abstain), MCP `sovctx_ground`,
`sovctx_ask` with `draft` (adds `grounding`), `sovctx_finding` refuses with exit 6 `ungrounded`; Findings store
`grounding_score` and `grounding_grade`. Limits: claim extraction is pattern-based (English, finance and law predicates
so far); money amounts and percentages are untyped, so they block acceptance rather than pass.

**Models** (`src/sovharness/providers.py`, `research/MODELS-GATEWAYS-SKILLS.md`): in-process GGUF, llama-server, Ollama,
LM Studio, vLLM and any OpenAI-style URL run with no egress; Anthropic, OpenRouter (data_collection=deny, ZDR,
require_parameters) and Vercel AI Gateway (ZDR) only with `SOVCTX_ALLOW_REMOTE=1`. The MCP server also speaks the stateless
2026-07-28 revision (`server/discover`). Agent Skill: `skills/relate-graph-memory/SKILL.md`.

## Run

```
python3 -m pytest -q harness/tests            # 44 tests, ~15 s, temp copies of the store
python3 harness/bench/codemode_bench.py
python3 harness/bench/intent_bench.py [--questions bench/intent_questions_blind2.json --tag x]
python3 harness/bench/two_agent_demo.py
SOVCTX_TOOLS=code PYTHONPATH=src:harness/src python3 -m sovharness.server   # MCP: 7-tool code profile; unset = 19 tools
SOVCTX_SHARED=/path/shared.rl enables sovctx_publish; the committed store is never written.
```

Spec: `openspec/changes/add-code-mode-intent/`. Ontology: `ontology/harness.jsonld` (Query = prov:Plan, Finding = prov:Entity + oa:Annotation, CONCERNS = oa:hasTarget, intents = SKOS scheme). Research with citations: `research/RESEARCH.md`.

Limits: scripted agents, not model-written programs; tokens via cl100k, not Claude's tokenizer; the AST allowlist is defense in depth, not isolation (no network namespace); intent rules are regex plus entity resolution, so new phrasings will miss until added (first-run blind accuracy is the honest number).
