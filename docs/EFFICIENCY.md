# Efficiency: rules first, small context, one call instead of nine

In one line: a configured model is called for 12 of 16 test questions instead of 16 (the 4 answered by rules are correct,
and 3 of those 4 are the guided-check chips, written for the router); a 9-citation brief is one `sovctx check` (399 ms
here) instead of nine `sovctx why` lookups (2,160 ms). Sizes below are bytes and characters, not tokens.

Measured on 2026-12-11 on one Linux machine (4 CPUs, Python 3.13), no model server, record
[`docs/measured/20261211-efficiency.json`](measured/20261211-efficiency.json). Re-run with `make efficiency`, which
rewrites that record (`python tools/measure_record.py efficiency`, which calls `tools/efficiency.py`); timings move a little
from run to run, so after a re-run update the figures on MEASURED.md, the README row and this page, or
`python3 tools/check_measured.py` (which checks the numbers on [MEASURED.md](MEASURED.md) against the record) fails.

## What changed
- **Routing: rules first, model only when needed** (`src/sovctx/agent.py`). `chat()` used to send every question to the
  model whenever one was configured. It now runs the deterministic router first and answers by rules when `confident()`
  holds: a rule matched (not the full-text fallback); a tool that takes an id got one that exists in the store (typed id,
  statute citation, reporter citation or case name, which the router now resolves; an ambiguous case name resolves to
  nothing); the tool returned rows; the question names at most one case, statute or id ("does X rest on Y" needs both);
  and it asks for no rank, filter, negation or comparison ("among", "which three", "only", "not", "newest", "compare" ...)
  and no count or date window, except with `sovctx_as_of`, whose result is a count on a date. Otherwise the model is
  probed and called; when the rule's own tool fails (an id it cannot find) the model is asked too, and with no model the
  error is raised as before. Each answer carries `route` (`rules`, `model` or `rules (model unavailable)`) and
  `route_why`; a rules answer given only because the model is down says so in `note`. "Is X still good law?" now routes
  to `why`, which shows the proof path; it is not a legal conclusion.
- **Context: compact tool results** (`src/sovctx/compact.py`). What the model reads was `json.dumps(result)` cut at a fixed
  length, which could end mid-string. It is now capped rows (12), nulls and empties dropped, a field repeated in every row
  stated once (`<key>_same`), long strings cut, ids and the proof path (premises, rule, reading, verdict) never cut, and
  `<key>_cut` plus `more` saying how many rows were left out and how to get them. Always valid JSON. Chat history sent to
  the model is the newest turns within 4,000 characters. MCP agents get the same with `SOVCTX_COMPACT=1` (off by default,
  so existing clients see no change); `tools/list` then shows a `full` argument on every read tool, and `full: true` on a
  call returns every row. Note that a bare list result comes back as `{"rows": [...], "rows_cut": n, "more": ...}`.
- **Cache: repeated MCP reads** (`src/sovctx/mcp_server.py`). Read tools whose answer depends only on the store file and
  the arguments are cached in-process (64 entries, behind a lock for the threaded server), keyed on the file path, inode,
  size, modification and change time, the tool and every argument as sorted JSON, so any write or file replacement
  changes the key. A result is stored only if the key is the same after the call as before it and the file was last
  written more than 2 s earlier (two writes in one clock tick could keep size and time). `SOVCTX_CACHE=0` turns it off.
  Write tools, leases, plans and forecasts are never cached.

## Before and after (record 20261211-efficiency, 2026-12-11)
| What | Before | After |
|---|---|---|
| Model calls, 13 benchmark questions + 3 guided-check chips, model mocked to count calls | 16 of 16 | 12 of 16 |
| Answered by rules, scored against `bench/truth.json` or the chip's own node | 0 | 4 of 16, 4 correct, 0 wrong (1 of 13 benchmark, 3 of 3 chips) |
| Router time per question (route, one read tool, the confidence test) | | median 8.79 ms, p95 71.85 ms over 320 runs |
| Tool-result bytes sent to the model, summed over the 16 | 27,009 | 19,567 (-28%) |
| Tool results cut into invalid JSON | 3 of 16 | 0 |
| Chat history characters, synthetic 20 turns of 2,000 | 12,000 | 3,000 |
| MCP `sovctx_agenda` (domain law), bytes | 25,455 | 5,377 (-79%) |
| MCP `sovctx_why` ("18 P.3d 1277"), bytes | 2,720 | 2,293 (-16%) |
| MCP `sovctx_check` (examples/brief.txt), bytes | 4,049 | 2,971 (-27%) |
| 9 citations: 9 `why` calls, then one `check` call, MCP in-process | 1139.0 ms, 10,085 bytes | 302.8 ms, 4,049 bytes |
| 9 citations: 9 `sovctx why` runs, then one `sovctx check`, CLI processes | 2,160 ms, 5,210 bytes | 399 ms, 2,438 bytes |
| `sovctx agenda --domain law`: `--mode json`, then the default table | 52,585 bytes | 2,168 bytes |
| The same MCP agenda call repeated: no cache, then a cache hit | 100.0 ms | 0.02 ms |

Read the 4 of 16 plainly: 3 are the guided-check chip questions ("Is Williams v. Lara still good law?", "What depends on
C.R.S. 5-12-102?"), which name one case or statute and were written for the router. On the 13 benchmark questions alone
the router answers 1 and the model is still called for 12 of 13; those 12 all ask it to count, rank or join (the
benchmark was written to need several tools), and the router hands them on instead of returning one tool's rows as if
they answered. The saving is on everyday single-case questions, not on the benchmark.

For a lawyer checking a brief: `sovctx check` reads every citation in one call and prints one status line per citation
(lost footing, re-check, still stands, several matches); `sovctx why <citation>` then gives the proof for the ones that
need it. On the 9-citation sample brief that is 399 ms for the whole check against 2,160 ms for nine `why` lookups, on this
machine, as CLI processes.

## What this does not measure
- **Tokens.** `tiktoken` could not load an encoding offline here, so sizes are UTF-8 bytes and characters. The record's
  `tokenizer` field says which was used; run `make efficiency` where an encoding loads to get token counts too.
- **Model latency or answer quality.** No model server ran; the mock only counts calls.
- **Dollars.** At a price of $P per million input tokens, which you set, the saving is roughly
  (tokens before - tokens after) x P / 1,000,000 per question; this repo states no price.
