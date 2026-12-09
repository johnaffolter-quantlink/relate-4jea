#!/usr/bin/env bash
# make demo-agents-live: two model-driven agents on finance data alignment. Live when a model is configured, else replays the recording.
# Local first, no egress:
#   SOVCTX_GGUF=/path/model.gguf                         -> llama-cpp-python in process
#   a running llama-server / Ollama / LM Studio / vLLM   -> found on loopback (SOVCTX_PROVIDER=ollama SOVCTX_LLM_MODEL=qwen2.5:3b to pin)
# Remote, opt-in only (SOVCTX_ALLOW_REMOTE=1):
#   SOVCTX_PROVIDER=anthropic ANTHROPIC_API_KEY=...      -> Haiku
#   SOVCTX_PROVIDER=openrouter OPENROUTER_API_KEY=...    -> data_collection=deny + ZDR endpoints only
#   SOVCTX_PROVIDER=vercel AI_GATEWAY_API_KEY=...        -> Vercel AI Gateway with zero data retention
# `python3 -m sovharness.providers` prints the matrix and what is allowed now.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
REC="$HERE/runs/qwen3b-cpu/replay.jsonl"
SRC="$HERE/../src"
if PYTHONPATH="$SRC${PYTHONPATH:+:$PYTHONPATH}" python3 -c 'import sys; from sovharness import providers as p; sys.exit(0 if p.choose() else 1)' 2>/dev/null; then
  DB="${SOVCTX_FIN_DB:-/tmp/sovctx-finance.rl}"
  [[ -f "$DB" ]] || python3 "$HERE/build_finance_store.py" --out "$DB"
  python3 "$HERE/agents.py" --db "$DB" --seeds "${SEEDS:-1}" --out "$HERE/runs/live-$(date +%Y%m%d-%H%M%S)"
else
  echo "no model configured: replaying the recorded run ($REC)"
  python3 "$HERE/replay.py" "$REC" --seed 1 --pace "${PACE:-0.15}" --frames "$HERE/runs/qwen3b-cpu/frames.json"
  cat "$HERE/runs/qwen3b-cpu/results.md"
fi
