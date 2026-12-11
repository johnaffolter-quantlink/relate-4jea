"""An agent that starts with nothing, discovers what it can do, loads its own guide and templates, then runs them.

Everything below is a real call to this repo's MCP server (stdio JSON-RPC) on a scratch copy of the store.
No model is called. Run: python3 demo/agent_from_scratch.py   (about 10 s)
"""

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
tmp = Path(tempfile.mkdtemp())
store = tmp / "scratch.rl"
shutil.copy(ROOT / "store" / "sovctx.rl", store)
env = {"PYTHONPATH": str(ROOT / "src"), "PATH": "/usr/bin:/bin:/usr/local/bin", "SOVCTX_SESSION": "agent-from-scratch"}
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


def call(tool, **args):
    r = rpc("tools/call", {"name": tool, "arguments": args})
    txt = r["content"][0]["text"]
    try:
        out = json.loads(txt)
    except ValueError:
        out = txt
    rows = out.get("rows") if isinstance(out, dict) else None
    size = f"{len(rows)} rows" if rows is not None else f"{len(txt)} chars"
    if "--raw" in sys.argv:
        print("   ", txt[:240])
    print(f"  > {tool}({json.dumps(args, ensure_ascii=False)[:90]})  ->  {size}")
    return out


def step(n, title):
    print(f"\n{n}. {title}")


print("Agent starts with no memory of this repo.")
step(1, "Discover: what can I do here?")
rpc(
    "initialize",
    {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "scratch-agent", "version": "0"}},
)
tools = rpc("tools/list")["tools"]
print(f"  {len(tools)} tools listed over MCP; first few: " + ", ".join(t["name"] for t in tools[:5]))

step(2, "Load my guide: the repo's skill file and the guides it ships")
skill = (ROOT / "skill" / "SKILL.md").read_text()
rules = [ln for ln in skill.splitlines() if ln[:2] in ("1.", "2.", "3.", "4.")]
print(f"  skill loaded ({len(skill.splitlines())} lines); rules I will follow:")
for ln in rules[:3]:
    print("    " + ln[:110])
guides = sorted((ROOT / "guides").glob("*.json"))
print("  guides: " + ", ".join(f"{g.stem} ({len(json.loads(g.read_text())['cells'])} cells)" for g in guides))

step(3, "Load templates: list them, then let the graph pick one for my question")
tpls = call("sovctx_templates")["templates"]
print(f"  {len(tpls)} query templates, e.g. " + ", ".join(t["id"] for t in tpls[:4]))
ans = call("sovctx_template_ask", question="what rests on Tex. Tax Code § 151.051")
print("  template chosen: " + str(ans.get("template") or ans.get("id") or list(ans)[:3]))

step(4, "Run: find what to review, then why, then decide")
agenda = call("sovctx_agenda", limit=3)
top = agenda["items"][0]
tid = top["subject"]
print(
    f"  {agenda['open']} open flags; top: {top['text']} ({top['rule']}, strength {top['strength']}, {top['lag_days']} days after the amendment)"
)
call("sovctx_why", id=tid)
call(
    "sovctx_review",
    id=tid,
    verdict="needs-info",
    reason="amendment postdates the decision; no reviewer has read it yet",
)

step(5, "Check my own work: what I did, from the graph")
calls = call("sovctx_calls")
print(f"  recorded calls this session: {len(calls)}")
call("sovctx_why", id=tid)  # the verdict I just recorded is now part of the shared memory

p.stdin.close()
p.wait(timeout=10)
shutil.rmtree(tmp, ignore_errors=True)
print("\nDone. The committed store was never written (scratch copy).")
