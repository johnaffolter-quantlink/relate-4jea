# Measured

Every number on this page is in the record it cites (`docs/measured/<id>.json`: command, machine, raw values, the strings
shown). `python tools/check_measured.py` fails when a number is not in its record or the store changed since.
Rebuild a record with `python tools/measure_record.py <headline|evidence|coordination|codemode|interprets>`.

<!-- measured: 20261210-headline -->
Decisions that rest on a statute amended after they were decided: 220 of 654 (34%).

<!-- measured: 20261210-evidence -->
Law flags with direct amendment history behind them: 24 of 291. The rest are weaker, and the page says so.

<!-- measured: 20261210-coordination -->
Root causes taken twice by three scripted agents over 20 seeds: 10.85 of 24 with no coordination, 0 of 24 with leases, at 43.9 claim calls.
The agents are scripted (seeded random picks near the top of the agenda), not model sessions. A lease refuses a second claim
on the same node or a linked one, so zero duplicates with leases is true by construction; what this record measures is the
cost of getting there, in claim calls (refused claims included), not tokens.

<!-- measured: 20261210-codemode -->
Tool calling against code mode over 7 scripted tasks, answers equal on all: 73 to 14 calls, 115,942 to 32,992 input tokens (-72%).
Both arms are scripted programs, not a model: tool mode makes the calls a model would make, code mode runs the program a
model would write, and tokens are counted with a tiktoken encoding (named in `harness/bench/codemode_bench.py`) over the JSON a model
would read, with no prompt caching. Claude's tokenizer differs, so read the ratio, not the absolute counts.
This record predates two changes to the tools it calls: the agent-steps tool, which had been registered under the same name as `sovctx_timeline` and shadowed it, is now `sovctx_steps`, and `sovctx_timeline` rows now carry a `repeal` field. It has not been re-measured since, so the tool-mode token counts on today's code may differ slightly.

<!-- measured: 20261211-interprets -->
Flagged decisions that interpret the amended statute: 52 of 220; the other 168 of 220 only cite it. Stale law edges marked interprets: 64 of 291.
`interprets` is the source corpus's per-statute flag on each decision, copied by `tools/make_law_sample.py` and stored on the
`RESTS_ON` edge at import (`src/sovctx/domains.py`); this repo does not re-derive it. `sovctx agenda` and the guided check
list interpreting decisions first.

<!-- measured: 20261211-efficiency -->
Rules first, model only when needed, over the benchmark questions and the guided-check chips with a mocked model that only counts calls: model calls 16 to 12 of 16; answered by rules 4 of 16, 4 correct, 0 wrong (1 of 13 benchmark, 3 of 3 chips; the chips name one case or statute and were written for the router); router time median 8.79 ms, p95 71.85 ms over 320 runs.
Tool results sent to the model, bytes summed over those questions: 27,009 to 19,567 (-28%); results cut into invalid JSON: 3 of 16 to 0. Chat history, synthetic: 12,000 to 3,000 characters.
MCP results with SOVCTX_COMPACT=1, bytes: sovctx_agenda 25,455 to 5,377 (-79%), sovctx_why 2,720 to 2,293 (-16%), sovctx_check 4,049 to 2,971 (-27%).
One check call for the 9 citations in the sample brief against 9 why calls: MCP 302.8 ms and 4,049 bytes against 1139.0 ms and 10,085 bytes; CLI 399 ms and 2,438 bytes against 2,160 ms and 5,210 bytes.
Agenda from the CLI: 2,168 bytes table against 52,585 bytes JSON. A repeated MCP agenda call: 100.0 ms to 0.02 ms with the in-process cache.
No tokenizer encoding could be loaded offline here, so sizes are bytes and characters, not tokens; no model latency is claimed. Details: [EFFICIENCY.md](EFFICIENCY.md).

## Not recorded yet
The SEC non-reliance precision and recall are reported by the author. The labeling script is not in this repo or its git history, so they are not reproducible here. They are quoted only in [LENSES.md](LENSES.md), which says so.
