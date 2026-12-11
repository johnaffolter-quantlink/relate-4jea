"""An agent loop: plan, recurse over dependents, filter, rerank, act, then choose its next step. Repeat.

Real calls to this repo's MCP server (stdio JSON-RPC) on a scratch copy of the store. No model is called:
the plan, filter and rerank are plain rules shown on screen. Run: python3 demo/agent_loop.py [--rounds 3]
"""

import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ROUNDS = int(sys.argv[sys.argv.index("--rounds") + 1]) if "--rounds" in sys.argv else 3
MIN_STRENGTH = 0.6  # filter: below this the flag rests on metadata only
tmp = Path(tempfile.mkdtemp())
store = tmp / "scratch.rl"
shutil.copy(ROOT / "store" / "sovctx.rl", store)
env = {"PYTHONPATH": str(ROOT / "src"), "PATH": "/usr/bin:/bin:/usr/local/bin", "SOVCTX_SESSION": "agent-loop"}
p = subprocess.Popen(
    [sys.executable, "-m", "sovctx.mcp_server", "--db", str(store)],
    stdin=subprocess.PIPE,
    stdout=subprocess.PIPE,
    text=True,
    env=env,
    cwd=ROOT,
)
_id = 0


def rpc(method, params=None):
    global _id
    _id += 1
    p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": _id, "method": method, "params": params or {}}) + "\n")
    p.stdin.flush()
    r = json.loads(p.stdout.readline())
    if "error" in r:
        raise SystemExit(f"{method}: {r['error']['message']}")
    return r["result"]


calls = 0


def call(tool, **args):
    global calls
    calls += 1
    return json.loads(rpc("tools/call", {"name": tool, "arguments": args})["content"][0]["text"])


def reach(node, depth=2, seen=None):
    """Recursion: everything that rests on `node`, to `depth` hops, through the MCP dependents tool."""
    seen = seen if seen is not None else set()
    if depth == 0:
        return seen
    for row in call("sovctx_dependents", id=node)["rows"]:
        if row["id"] not in seen:
            seen.add(row["id"])
            reach(row["id"], depth - 1, seen)
    return seen


rpc(
    "initialize",
    {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "loop-agent", "version": "0"}},
)
print("Goal: review the flags whose loss would spread furthest. Budget: %d rounds, 1 review per round." % ROUNDS)
llm = os.environ.get("SOVCTX_LLM_URL")
print(
    "Model: "
    + ("an endpoint is configured; this loop still ranks with rules" if llm else "none configured; rules only")
    + "\n"
)
reviewed = []
for rnd in range(1, ROUNDS + 1):
    agenda = call("sovctx_agenda", limit=40)
    items = [i for i in agenda["items"] if i["subject"] not in reviewed]
    kept = [i for i in items if i["strength"] >= MIN_STRENGTH and i.get("support")]
    print(
        f"Round {rnd}: {agenda['open']} open flags; read {len(items)}, kept {len(kept)} with strength >= {MIN_STRENGTH}"
    )
    if not kept:
        print("  nothing left above the threshold: stop")
        break
    scored = []
    for it in kept[:8]:
        blast = len(reach(it["support"]))
        scored.append((it["strength"] * (1 + math.log1p(blast)), blast, it))
    scored.sort(key=lambda s: -s[0])
    print("  rerank by strength x (1 + ln(1 + blast radius)), blast radius = what rests on its support, 2 hops:")
    for sc, blast, it in scored[:3]:
        print(f"    {sc:5.2f}  blast {blast:3d}  {it['text'][:52]}")
    sc, blast, top = scored[0]
    print(f"  act: review {top['subject']} as needs-info")
    res = call(
        "sovctx_review",
        id=top["subject"],
        verdict="needs-info",
        reason=f"round {rnd}: blast radius {blast}, strength {top['strength']}",
    )
    reviewed.append(top["subject"])
    nxt = call("sovctx_agenda", limit=1)
    print(
        f"  recorded {res.get('created', '?')[:24]}; next step: re-read the agenda ({nxt['open']} open) and pick again\n"
    )

print(
    f"Done: {len(reviewed)} reviews recorded in {calls} MCP calls on a scratch copy; the committed store was never written."
)
p.stdin.close()
p.wait(timeout=10)
shutil.rmtree(tmp, ignore_errors=True)
