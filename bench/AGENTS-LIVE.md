# Real agents on one store

`bench/coord_bench.py` simulates agents. `bench/agents_live.py` runs them as real processes, each calling a language model, so a collision costs what it costs in practice: a model call whose answer is thrown away.

Setup: 3 agent processes, 4 reviewer notes each, one desk process that owns the store (Relate allows one opener) and is the only writer. A uniqueness constraint on `AgentNote.target` makes the store refuse a second note on the same root cause. `--kill-every 3` SIGKILLs another agent after every third landing. The desk releases its leases as "abandoned", and a replacement process takes over the remaining work. At the end the store is reopened from disk.

## Result (free model `nvidia/nemotron-3.5-lightning`, $0, `bench/runs/agents-live-nemotron.json`)

| mode | model calls | wasted | tokens | wasted tokens | refused claims | killed | seconds | notes after reopen | duplicates |
|---|---|---|---|---|---|---|---|---|---|
| blind | 43 | 31 | 8,899 | 6,417 | 0 | 3 | 34.2 | 12 / 12 | 0 |
| leases (`coord.claim`) | 12 | 0 | 2,466 | 0 | 5 | 2 | 21.7 | 12 / 12 | 0 |

- **Leases** cut model calls by 72%, from 43 to 12, and wasted tokens from 6,417 to 0. A refused claim costs no model call.
- **Durability:** both modes kept every landed note exactly once after the kills and the reopen.

## Storage and durability (opt-in)

`--crash-desk --layout rl|dir|dir-json|all --durability full|everysecond|snapshot|all --commits N` writes N probes to a fresh store, SIGKILLs the writer the moment the N-th write is acknowledged, and reopens. Layouts: a single `.rl` file, or a directory store with the parquet or the json codec (`RELATE_SNAPSHOT_FORMAT`; json writes one readable `graph.json` that `git diff` can review). The mode is `RELATE_DURABILITY_MODE`. Result for 2,000 writes (`bench/runs/crash-matrix.json`):

| layout | full | everysecond | snapshot |
|---|---|---|---|
| `.rl` file | 2,000 kept, ~2,000 writes/s | **all 2,000 lost**, ~6,400/s | **all 2,000 lost**, ~6,100/s |
| directory, parquet | 2,000 kept, ~2,300/s | 2,000 kept, ~6,800/s | 2,000 kept, ~5,800/s |
| directory, json | 2,000 kept, ~2,300/s | 2,000 kept, ~6,200/s | 2,000 kept, ~7,100/s |

- `full` is the only mode that keeps every acknowledged write in every layout, at about a third of the write rate. It stays the default here, and the agents bench uses it.
- The `.rl` losses match Relate's durability guide: a killed process loses the window, not only a power cut.
- The directory stores kept their writes after a process kill because their WAL file already sat in the operating system's cache. A power cut would still lose the window, and this bench cannot simulate one. Read the directory rows as "survives a killed process", not "durable".
- When an agent's memory should be reviewed in a pull request, use a directory store with the json codec (Relate's "diffable memory" guide).

Options weighed:
- **Unique constraint only (blind):** safe, but it pays for every collision with a model call.
- **Leases before thinking (chosen):** they cost one cheap desk round trip.
- **One fixed work queue per agent:** no collisions, but a killed agent's work stalls until someone reassigns it. Leases expire and are released on a kill instead.

## Run

```bash
PYTHONPATH=src python3 bench/agents_live.py --mode both --kill-every 3 --offline-ms 300   # no model
SOVCTX_LLM_URL=https://openrouter.ai/api/v1 SOVCTX_LLM_MODEL=nvidia/nemotron-3.5-lightning:free SOVCTX_ALLOW_REMOTE=1 \
  PYTHONPATH=src python3 bench/agents_live.py --mode both --kill-every 3 --out run.json        # real model
PYTHONPATH=src python3 bench/agents_live.py --crash-desk --layout all --durability all --commits 2000
python3 bench/agents_lanes.py run.json -o lanes.html    # swim lanes: landed, wasted call, refused claim, killed
```

The default model is local (Ollama on 127.0.0.1). A remote URL needs `SOVCTX_ALLOW_REMOTE=1`. Reasoning is switched off in the request: with reasoning on, the free model spent its whole reply budget thinking and returned no text.

Test: `tests/test_agents_live.py` runs the same bench offline (about 35 s).
