"""Real agents, one store: collisions, killed agents and the write-ahead log, measured.

bench/coord_bench.py simulates agents. Here each agent is a separate process that calls a language model, so a collision
costs what it costs in practice: a model call whose answer is thrown away. One desk process owns a scratch copy of the
store (relate allows one opener) and is the only writer; agents ask it for context, leases and landings over pipes.

  blind   an agent picks a root cause, reads its context, asks the model for a reviewer note, then tries to land it.
          If another agent already landed a note on that root cause, the desk refuses and the model call is wasted.
  leases  the agent claims the root cause first (`coord.claim`, kind=edit). A refused claim costs no model call.

--kill-every N kills one agent process after every N landings; the desk releases its leases ("abandoned") and starts a
replacement under a new name that takes over the remaining work. At the end the desk closes the store and a fresh
connection reopens it from disk: every landed note must be there exactly once (relate commits through its WAL).
--crash-desk instead kills the writer itself with SIGKILL after some commits and reopens the store: what was committed
before the kill must all be there.

Model: an OpenAI-compatible endpoint, local by default (Ollama on 127.0.0.1:11434). Env SOVCTX_LLM_URL, SOVCTX_LLM_MODEL,
SOVCTX_LLM_KEY; a remote URL needs SOVCTX_ALLOW_REMOTE=1, as everywhere in sovctx. --offline-ms N replaces the model with a
fixed N ms wait (for tests and CI).

Run:  PYTHONPATH=src python3 bench/agents_live.py --mode both [--kill-every 3] [--offline-ms 300]
      PYTHONPATH=src python3 bench/agents_live.py --crash-desk [--layout rl|dir|dir-json|all] [--durability full|everysecond|snapshot|all]
"""

from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import os
import random
import shutil
import signal
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path

import relate

MP = mp.get_context("spawn")  # never fork a process that holds a native store handle
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from sovctx import coord  # noqa: E402
from sovctx import reason as R  # noqa: E402

AGENTS = ["a1", "a2", "a3"]
TASKS, WINDOW = 4, 8  # notes per agent; each agent picks from the top WINDOW root causes, in its own seeded order
LOCAL = "http://127.0.0.1:11434/v1"


# ---------- the model (agent side) ----------
def model_cfg():
    url = os.environ.get("SOVCTX_LLM_URL", LOCAL).rstrip("/")
    host = urllib.parse.urlparse(url).hostname
    if host not in ("localhost", "127.0.0.1", "::1") and os.environ.get("SOVCTX_ALLOW_REMOTE") != "1":
        raise SystemExit(
            f"{url} is not local: set SOVCTX_ALLOW_REMOTE=1 to use it, or --offline-ms to run without a model"
        )
    return url, os.environ.get("SOVCTX_LLM_MODEL", "gemma4"), os.environ.get("SOVCTX_LLM_KEY", "none")


def think(ctx: dict, offline_ms: int, cfg) -> tuple[str, int]:
    """One model call: a one-sentence reviewer note for a root cause. Returns (text, tokens)."""
    if offline_ms:
        time.sleep(offline_ms / 1000)
        return (
            f"Re-read {ctx['what']} as amended {ctx['last_change']} before relying on its {ctx['flags']} decisions.",
            0,
        )
    url, model, key = cfg
    prompt = (
        "You review legal reliance. In one sentence of at most 30 words, tell a reviewer what to check first. "
        "Use only these facts; do not invent case names.\n" + json.dumps(ctx)
    )
    body = json.dumps(
        {
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "max_tokens": 600,
            "temperature": 0,
            "reasoning": {"enabled": False},
        }
    ).encode()
    for attempt in range(6):
        req = urllib.request.Request(
            url + "/chat/completions", body, {"Content-Type": "application/json", "Authorization": f"Bearer {key}"}
        )
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                out = json.load(r)
            text = (out["choices"][0]["message"].get("content") or "").strip()
            if text:
                return text, int(out.get("usage", {}).get("total_tokens", 0))
        except Exception as e:  # rate limits on free tiers: back off and retry
            if attempt == 5:
                raise
            time.sleep(2 * (attempt + 1) + random.random())
    raise RuntimeError("the model returned no text")


# ---------- an agent process ----------
def agent_main(name, prefs, quota, mode, offline_ms, req_q, rep_q):
    cfg = None if offline_ms else model_cfg()

    def ask(op, **kw):
        req_q.put((name, op, kw))
        return rep_q.get()

    landed = 0
    for rc in prefs:
        if landed >= quota:
            break
        lease = None
        if mode == "leases":
            r = ask("claim", target=rc)
            if not r["granted"]:
                continue  # refused before thinking: costs no model call
            lease = r["lease"]
        ctx = ask("context", target=rc)
        if ctx.get("taken") and mode == "leases":
            ask("release", lease=lease, outcome="already-done")
            continue
        t0 = time.time()
        text, tokens = think(ctx, offline_ms, cfg)
        r = ask("land", target=rc, text=text, tokens=tokens, think_s=round(time.time() - t0, 2), lease=lease)
        if r["landed"]:
            landed += 1
    ask("done")


# ---------- the desk (owns the store) ----------
def desk(store: Path, mode: str, seed: int, offline_ms: int, kill_every: int):
    conn = relate.connect(str(store))
    conn.execute("CREATE CONSTRAINT note_target IF NOT EXISTS FOR (n:AgentNote) REQUIRE n.target IS UNIQUE")
    groups = R.triage(conn, "law", 10**6)["groups"]
    by_id = {g["root_cause"]: g for g in groups}
    order = [g["root_cause"] for g in groups]
    rng = random.Random(seed)
    req_q = MP.Queue()
    procs, reps, remaining, stats = {}, {}, {}, []
    log = {
        "model_calls": 0,
        "wasted_calls": 0,
        "tokens": 0,
        "wasted_tokens": 0,
        "refused_claims": 0,
        "killed": 0,
        "events": [],
    }

    def start(name, prefs, quota):
        reps[name] = MP.Queue()
        p = MP.Process(target=agent_main, args=(name, prefs, quota, mode, offline_ms, req_q, reps[name]), daemon=True)
        p.start()
        procs[name] = p
        remaining[name] = quota

    for a in AGENTS:
        start(a, rng.sample(order[:WINDOW], WINDOW) + order[WINDOW : WINDOW + 20], TASKS)
    landings, gen, t_start = 0, 0, time.time()
    while procs:
        name, op, kw = req_q.get()
        if name not in procs:  # a message from an agent that was killed: fenced, ignored
            continue
        rep = reps[name]
        if op == "claim":
            r = coord.claim(conn, name, kw["target"], "edit", "agents_live", ttl_min=10)
            if not r["granted"]:
                log["refused_claims"] += 1
                log["events"].append(
                    {"t": round(time.time() - t_start, 2), "agent": name, "kind": "refused", "target": kw["target"]}
                )
            else:
                log["events"].append(
                    {"t": round(time.time() - t_start, 2), "agent": name, "kind": "lease", "target": kw["target"]}
                )
            rep.put({"granted": r["granted"], "lease": r.get("lease")})
        elif op == "context":
            g = by_id[kw["target"]]
            taken = bool(
                conn.execute("MATCH (n:AgentNote {target: $t}) RETURN count(n) AS n", {"t": kw["target"]}).fetchall()[
                    0
                ]["n"]
            )
            rep.put({k: g[k] for k in ("what", "kind", "flags", "events", "last_change", "action")} | {"taken": taken})
        elif op == "release":
            coord.release(conn, kw["lease"], kw["outcome"])
            rep.put({})
        elif op == "land":
            log["model_calls"] += 1
            log["tokens"] += kw["tokens"]
            try:
                conn.execute(
                    "MATCH (t {id: $t}) CREATE (n:AgentNote {target: $t, agent: $a, text: $x, tokens: $k, think_s: $s})-[:NOTE_ON]->(t)",
                    {"t": kw["target"], "a": name, "x": kw["text"], "k": kw["tokens"], "s": kw["think_s"]},
                )
                ok = True
            except relate.IntegrityError as e:
                if "uniqueness" not in str(e):
                    raise
                ok = False  # the uniqueness constraint: someone else landed this root cause first
                log["wasted_calls"] += 1
                log["wasted_tokens"] += kw["tokens"]
            if kw.get("lease"):
                coord.release(conn, kw["lease"], "done" if ok else "duplicate")
            log["events"].append(
                {
                    "t": round(time.time() - t_start, 2),
                    "agent": name,
                    "kind": "landed" if ok else "duplicate",
                    "target": kw["target"],
                }
            )
            rep.put({"landed": ok})
            if ok:
                landings += 1
                remaining[name] -= 1
                if kill_every and landings % kill_every == 0 and remaining[name] > 0:
                    # kill a different agent, mid-work, and replace it
                    victims = [v for v in procs if v != name and remaining[v] > 0]
                    if victims:
                        v = rng.choice(victims)
                        os.kill(procs[v].pid, signal.SIGKILL)
                        procs[v].join()
                        del procs[v]
                        for lease in coord.leases(conn)["leases"]:
                            if lease["agent"] == v:
                                coord.release(conn, lease["id"], "abandoned")
                        gen += 1
                        log["killed"] += 1
                        log["events"].append({"t": round(time.time() - t_start, 2), "agent": v, "kind": "killed"})
                        start(
                            f"{v.split('r')[0]}r{gen}",
                            rng.sample(order[:WINDOW], WINDOW) + order[WINDOW : WINDOW + 20],
                            remaining.pop(v),
                        )
        elif op == "done":
            procs.pop(name).join(timeout=5)  # a joined child may wait on its queue feeder; never block the desk on it
    log["wall_s"] = round(time.time() - t_start, 1)
    conn.close()
    # reopen from disk: every landed note must be there once
    c2 = relate.connect(str(store), read_only=True)
    rows = c2.execute("MATCH (n:AgentNote) RETURN n.target AS t").fetchall()
    c2.close()
    targets = [r["t"] for r in rows]
    log.update(
        notes_after_reopen=len(targets),
        duplicate_notes=len(targets) - len(set(targets)),
        expected_notes=len(AGENTS) * TASKS,
    )
    return log


def _crash_writer(store, n_commit, w):
    c = relate.connect(store)
    t0 = time.perf_counter()
    for i in range(100_000):
        c.execute("CREATE (:CrashProbe {i: $i})", {"i": i})
        if i + 1 == n_commit:
            w.send((i + 1, round((i + 1) / (time.perf_counter() - t0))))  # acknowledged: n_commit statements returned
    c.close()


LAYOUTS = {"rl": ("s.rl", None), "dir": ("s", "parquet"), "dir-json": ("s", "json")}


def crash_desk(tmp: Path, n_commit: int = 25, layout: str = "rl", durability: str = "full"):
    """Kill the writer with SIGKILL right after n_commit acknowledged writes, then reopen the store.

    The store is created fresh in the chosen layout (a single .rl file, or a directory store with the parquet or json
    codec) and opened under the chosen durability mode (RELATE_DURABILITY_MODE: full, everysecond, snapshot). What a
    mode may lose is the point: the result says how many acknowledged writes survived."""
    name, codec = LAYOUTS[layout]
    store = tmp / f"{layout}-{durability}-{name}"
    env = {"RELATE_DURABILITY_MODE": durability}
    if codec:
        env["RELATE_SNAPSHOT_FORMAT"] = codec
    old = {k: os.environ.get(k) for k in env}
    os.environ.update(env)  # a spawned child reads the environment at start; the client reads these on open
    try:
        r, w = MP.Pipe(False)
        p = MP.Process(target=_crash_writer, args=(str(store), n_commit, w))
        p.start()
        acked, per_s = r.recv()
        os.kill(p.pid, signal.SIGKILL)  # pull the plug at once: no time for a background sync
        p.join()
    finally:
        for k, v in old.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
    c = relate.connect(str(store), read_only=True)
    n = c.execute("MATCH (p:CrashProbe) RETURN count(p) AS n, min(p.i) AS lo, max(p.i) AS hi").fetchall()[0]
    c.close()
    found = n["n"]
    return {
        "layout": layout,
        "durability": durability,
        "acknowledged_before_kill": acked,
        "writes_per_s": per_s,
        "found_after_reopen": found,
        "lost_acknowledged": max(acked - found, 0),
        "contiguous": found == 0 or n["hi"] - n["lo"] + 1 == found,
        "all_acknowledged_kept": found >= acked,
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--mode", choices=["blind", "leases", "both"], default="both")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--offline-ms", type=int, default=0, help="no model: each 'thought' is a fixed wait")
    ap.add_argument("--kill-every", type=int, default=0)
    ap.add_argument("--crash-desk", action="store_true")
    ap.add_argument(
        "--layout", choices=[*LAYOUTS, "all"], default="rl", help="--crash-desk store layout (all = every one)"
    )
    ap.add_argument(
        "--durability",
        choices=["full", "everysecond", "snapshot", "all"],
        default="full",
        help="--crash-desk RELATE_DURABILITY_MODE (all = every mode)",
    )
    ap.add_argument("--commits", type=int, default=25, help="--crash-desk acknowledged writes before the kill")
    ap.add_argument("--store", default=str(ROOT / "store" / "sovctx.rl"))
    ap.add_argument("--out", help="write the JSON result (with every event) here")
    a = ap.parse_args()
    tmp = Path(tempfile.mkdtemp(prefix="agents-live-"))
    try:
        if a.crash_desk:
            lays = list(LAYOUTS) if a.layout == "all" else [a.layout]
            durs = ["full", "everysecond", "snapshot"] if a.durability == "all" else [a.durability]
            runs = [crash_desk(tmp, a.commits, lay, dur) for lay in lays for dur in durs]
            res = runs[0] if len(runs) == 1 else {"runs": runs}
        else:
            res = {
                "agents": len(AGENTS),
                "notes_per_agent": TASKS,
                "window": WINDOW,
                "seed": a.seed,
                "model": "offline" if a.offline_ms else model_cfg()[1],
            }
            for m in ["blind", "leases"] if a.mode == "both" else [a.mode]:
                shutil.copy(a.store, tmp / f"{m}.rl")
                res[m] = desk(tmp / f"{m}.rl", m, a.seed, a.offline_ms, a.kill_every)
        if a.out:
            Path(a.out).write_text(json.dumps(res, indent=1))
        for m in ("blind", "leases"):
            if m in res:
                res[m] = {k: v for k, v in res[m].items() if k != "events"}
        print(json.dumps(res, indent=1))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
