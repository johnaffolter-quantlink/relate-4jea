"""The writes behind the Agents screen: pause or resume an agent, approve or decline a waiting run.

`sovctx control pause <agent>` / `resume <agent> --usd N` / `waiting` / `approve <run>` / `decline <run>`.

The page only shows these commands; it never writes. Each command touches one fixed file, with no path option, and nothing leaves the machine:
  pause / resume   ontology/agent-budgets.json   (an agent's monthly USD cap; 0 holds it to local work, which costs nothing)
  approve / decline improve/schedule-runs.jsonl  (one appended line; a run waits when its result was "changed" and nobody has decided)
Resume needs an explicit amount and never raises the shared cap: while SOVCTX_MONTHLY_CAP_USD is 0 the agent stays local, and it says so.
A decision is a record, not a change to the store: it does not edit store/sovctx.rl or the flag it came from.
"""

from __future__ import annotations

import argparse
import datetime as dt
import fcntl
import json
import math
import os
import re
import sys
from pathlib import Path

from . import calls
from .schedule_run import RUNS_LOG

DECISIONS = ("approved", "declined")
MAX_USD = 10_000.0
_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
_RUN = re.compile(r"[\w:.@+-]{1,120}")
_BY = re.compile(r"[\w .@+-]{1,60}")


class ControlError(ValueError):
    """A write that was refused, with the reason in plain words."""


def _agent(name) -> str:
    if not isinstance(name, str) or not _NAME.fullmatch(name):
        raise ControlError("an agent name is lowercase letters, digits and dashes, up to 64")
    return name


def _write_budget(agent, value, path):
    path = Path(path)
    try:
        t = json.loads(path.read_text())
    except FileNotFoundError:
        t = {"schema": "sovctx-agent-budgets/0.1", "default": None, "agents": {}}
    agents = t.setdefault("agents", {})
    was = agents.get(agent, t.get("default"))
    agents[agent] = value
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(t, indent=2) + "\n")
    os.replace(tmp, path)
    return None if was is None else float(was)


def pause(agent, path=None) -> dict:
    """Hold an agent to local work: its monthly cap becomes 0."""
    a = _agent(agent)
    return {"agent": a, "was": _write_budget(a, 0, path or calls.BUDGETS), "now": 0.0}


def resume(agent, usd, path=None) -> dict:
    """Give an agent a monthly cap. An explicit positive amount is required; the shared cap still applies."""
    a = _agent(agent)
    if isinstance(usd, bool) or not isinstance(usd, (int, float)) or not math.isfinite(usd) or not 0 < usd <= MAX_USD:
        raise ControlError(f"give an amount above 0 and up to {MAX_USD:g} dollars a month")
    was = _write_budget(a, float(usd), path or calls.BUDGETS)
    return {"agent": a, "was": was, "now": float(usd), "still_local": calls.cap_usd() <= 0}


def _rows(log):
    try:
        lines = Path(log).read_text().splitlines()
    except FileNotFoundError:
        return
    for line in lines:
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if isinstance(r, dict) and isinstance(r.get("runId"), str):
            yield r


def run_states(log=None) -> dict:
    """runId -> "waiting" (changed, nobody decided), "approved", "declined", or "" (no decision is asked)."""
    out, decided = {}, {}
    for r in _rows(log or RUNS_LOG):
        if r.get("kind") == "decision":
            if r.get("decision") in DECISIONS:
                decided[r["runId"]] = r["decision"]
        elif r["runId"] not in out or r.get("at", "") >= out[r["runId"]][0]:
            out[r["runId"]] = (r.get("at", ""), r.get("state"))
    return {k: decided.get(k) or ("waiting" if st == "changed" else "") for k, (_, st) in out.items()}


def waiting(log=None) -> list[dict]:
    """Runs whose result changed and that nobody has approved or declined, oldest first."""
    s = run_states(log)
    rows = [r for r in _rows(log or RUNS_LOG) if r.get("kind") != "decision" and s.get(r["runId"]) == "waiting"]
    return sorted({r["runId"]: r for r in rows}.values(), key=lambda r: r.get("at", ""))


def decide(run_id, decision, by, note="", log=None, now=None) -> dict:
    """Append one decision line for a waiting run. Refuses a run that is not waiting, so a decision is made once."""
    log = Path(log or RUNS_LOG)
    if decision not in DECISIONS:
        raise ControlError("a decision is approved or declined")
    if not isinstance(by, str) or not _BY.fullmatch(by.strip() or "\0"):
        raise ControlError("say who decided (--by)")
    if not isinstance(run_id, str) or not _RUN.fullmatch(run_id):
        raise ControlError("that is not a run id")
    rec = {
        "at": now or dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "kind": "decision",
        "runId": run_id,
        "decision": decision,
        "by": by.strip(),
        "note": str(note or "")[:300],
    }
    log.parent.mkdir(exist_ok=True)
    with open(log, "a+") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        if run_states(log).get(run_id) != "waiting":
            raise ControlError("that run is not waiting for a decision (it is unknown, unchanged, or already decided)")
        f.write(json.dumps(rec) + "\n")
    return rec


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="sovctx control", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("pause", help="hold an agent to local work (budget 0)").add_argument("agent")
    rs = sub.add_parser("resume", help="give an agent a monthly dollar cap")
    rs.add_argument("agent")
    rs.add_argument("--usd", type=float, required=True)
    sub.add_parser("waiting", help="list runs that wait for a decision")
    for name in ("approve", "decline"):
        p = sub.add_parser(name, help=f"{name} a waiting run")
        p.add_argument("run")
        p.add_argument("--by", required=True, help="who is deciding")
        p.add_argument("--note", default="")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "pause":
            print(json.dumps(pause(a.agent)))
        elif a.cmd == "resume":
            out = resume(a.agent, a.usd)
            print(json.dumps(out))
            if out["still_local"]:
                print("note: SOVCTX_MONTHLY_CAP_USD is 0, so this agent still does local work only", file=sys.stderr)
        elif a.cmd == "waiting":
            rows = waiting()
            print(f"{len(rows)} waiting")
            for r in rows:
                print(f"{r['runId']}  {r.get('at', '')}  schedule {r.get('schedule', '')}")
        else:
            print(json.dumps(decide(a.run, "approved" if a.cmd == "approve" else "declined", a.by, a.note)))
    except ControlError as e:
        print(f"refused: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
