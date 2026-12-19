"""Run due schedules without the page. See openspec/changes/simple-schedule/helper.md.

Mirrors explorer/schedule.js (rules, next runs, catch-up once, facts, digest). Read-only on the store; no model call.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import fcntl
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path
from zoneinfo import ZoneInfo

import relate

from . import calls
from . import queries as q
from . import reason as R

SCHEMA = "sovctx-schedule/0.1"
EVERY = ("once", "day", "weekday", "week", "month")
ON_CHANGE = ("changed", "always", "quiet")
SINKS = ("list", "canvas", "file")
DEFAULT_DB = R.ROOT / "store" / "sovctx.rl"
DEFAULT_FILE = R.ROOT / "improve" / "schedules.json"
RUNS_LOG = R.ROOT / "improve" / "schedule-runs.jsonl"
UI = R.ROOT / "ontology" / "ui-bindings.json"
HISTORY = 10


def _time(s):
    m = re.fullmatch(r"([01]\d|2[0-3]):([0-5]\d)", str(s or ""))
    return (int(m[1]), int(m[2])) if m else None


def valid_rule(r) -> bool:
    if not isinstance(r, dict) or r.get("every") not in EVERY:
        return False
    t = _time(r.get("at"))
    if not t or t[1] % 15:
        return False
    if r["every"] == "week":
        d = r.get("days")
        if not (isinstance(d, list) and d and all(isinstance(x, int) and 0 <= x <= 6 for x in d)):
            return False
    if r["every"] == "month" and not (isinstance(r.get("dom"), int) and 1 <= r["dom"] <= 28):
        return False
    return not (r["every"] == "once" and not re.fullmatch(r"\d{4}-\d\d-\d\d", str(r.get("date") or "")))


def valid_schedule(s) -> bool:
    try:
        dt.datetime.fromisoformat(str(s["createdAt"]).replace("Z", "+00:00"))
        ZoneInfo(s["tz"])
    except Exception:
        return False
    return (
        isinstance(s, dict)
        and isinstance(s.get("id"), str)
        and bool(s["id"])
        and isinstance(s.get("target"), dict)
        and s["target"].get("kind") == "node"
        and isinstance(s["target"].get("id"), str)
        and valid_rule(s.get("rule"))
        and s.get("onChange") in ON_CHANGE
        and s.get("sink") in SINKS
    )


def load_envelope(path: Path) -> dict:
    try:
        env = json.loads(Path(path).read_text())
    except (FileNotFoundError, ValueError):
        return {"schema": SCHEMA, "schedules": []}
    if not isinstance(env, dict) or env.get("schema") != SCHEMA or not isinstance(env.get("schedules"), list):
        return {"schema": SCHEMA, "schedules": []}
    return {"schema": SCHEMA, "schedules": [s for s in env["schedules"] if valid_schedule(s)]}


def _instant(y, mo, d, h, mi, tz: ZoneInfo) -> int:
    """Wall time to epoch ms. fold=0: a repeated time runs the first time; a skipped time moves forward by the gap."""
    local = dt.datetime(y, mo, d, h, mi, tzinfo=tz, fold=0)
    return int(local.timestamp() * 1000)


def next_runs(rule, from_ms, n, tz_name) -> list[int]:
    out = []
    if not valid_rule(rule):
        return out
    tz = ZoneInfo(tz_name)
    h, mi = _time(rule["at"])
    start = dt.datetime.fromtimestamp(from_ms / 1000, tz).date()
    for i in range(800):
        if len(out) >= n:
            break
        day = start + dt.timedelta(days=i)
        dow = (day.weekday() + 1) % 7  # JS: Sunday is 0
        e = rule["every"]
        hit = (
            e == "day"
            or (e == "weekday" and 1 <= dow <= 5)
            or (e == "week" and dow in rule["days"])
            or (e == "month" and day.day == rule["dom"])
            or (e == "once" and rule["date"] == day.isoformat())
        )
        if not hit:
            continue
        at = _instant(day.year, day.month, day.day, h, mi, tz)
        if at > from_ms:
            out.append(at)
    return out


def _ms(iso) -> float:
    return dt.datetime.fromisoformat(str(iso).replace("Z", "+00:00")).timestamp() * 1000


def _iso(ms) -> str:
    return (
        dt.datetime.fromtimestamp(ms / 1000, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.") + f"{int(ms) % 1000:03d}Z"
    )


def due_runs(s, now_ms):
    """Catch-up runs once, however many windows were missed. None when paused or nothing is due."""
    if s.get("paused"):
        return None
    since = _ms(s.get("lastRunAt") or s["createdAt"])
    if not since <= now_ms:
        return None
    hits, frm = [], since
    for _ in range(400):
        r = next_runs(s["rule"], frm, 1, s["tz"])
        if not r or r[0] > now_ms:
            break
        hits.append(r[0])
        frm = r[0]
    if not hits:
        return None
    return {"due": hits[-1], "missed": len(hits) - 1, "runId": s["id"] + "@" + _iso(hits[-1])}


def canonical(v) -> str:
    return json.dumps(v, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def digest(facts) -> str:
    return "sha256:" + hashlib.sha256(canonical(facts).encode()).hexdigest()


def facts_for(conn, node_id):
    """The same counts the page compares (explorer/workspace.js loadEvidence + schedule.js evidenceFacts)."""
    node = q.run(conn, _Q["node"], {"id": node_id}, 1)["rows"]
    if not node:
        return None
    sup = q.run(conn, _Q["supports"], {"id": node_id}, 13)["rows"][:12]
    dep = (q.run(conn, _Q["dependents"], {"id": node_id}, 1)["rows"] or [{}])[0]
    ev = len(q.run(conn, _Q["amends"], {"id": node_id}, 24)["rows"]) + len(
        q.run(conn, _Q["outdates"], {"id": node_id}, 24)["rows"]
    )
    return {
        "label": node[0]["label"],
        "supports": len(sup),
        "supportsStale": sum(1 for x in sup if x.get("stale")),
        "dependents": dep.get("n") or 0,
        "dependentsStale": dep.get("stale") or 0,
        "events": ev,
    }


_Q = {
    "node": "MATCH (n {id: $id}) RETURN labels(n)[0] AS label, coalesce(n.text, n.name, n.id) AS text LIMIT 1",
    "supports": "MATCH (n {id: $id})-[r:RESTS_ON]->(s) RETURN s.id AS id, r.stale AS stale ORDER BY r.stale DESC, s.id LIMIT 13",
    "dependents": "MATCH (d)-[r:RESTS_ON]->(n {id: $id}) RETURN count(d) AS n, sum(CASE WHEN r.stale THEN 1 ELSE 0 END) AS stale",
    "amends": "MATCH (e:Event)-[:AMENDS]->(n {id: $id}) RETURN e.id AS id LIMIT 24",
    "outdates": "MATCH (e:Event)-[x:OUTDATES]->(n {id: $id}) RETURN e.id AS id LIMIT 24",
}


def _labels() -> dict:
    d = json.loads(UI.read_text())
    return {x["term"]: x["text"] for x in d["labels"] if x["group"] == "sched"}


def describe_change(prev, nxt, t) -> str | None:
    if not prev:
        return None
    parts = []
    for k, key in (
        ("dependentsStale", "chg.stale"),
        ("dependents", "chg.deps"),
        ("supportsStale", "chg.supstale"),
        ("events", "chg.events"),
    ):
        d = nxt[k] - prev[k]
        if d:
            parts.append(t(key + (".more" if d > 0 else ".fewer")).replace("{n}", str(abs(d))))
    return "; ".join(parts) or None


def run_one(conn, s, why, run_id, now_iso, t):
    facts = facts_for(conn, s["target"]["id"])
    if facts is None:
        res = {"state": "failed", "text": t("err.gone")}
    else:
        dg = digest(facts)
        last = s.get("last")
        if not last:
            res = {"state": "first", "text": t("res.first.note"), "facts": facts, "digest": dg}
        elif dg == last["digest"]:
            res = {"state": "same", "text": t("res.same.note"), "facts": facts, "digest": dg}
        else:
            text = describe_change(last["facts"], facts, t) or t("res.changed.note")
            res = {"state": "changed", "text": text, "facts": facts, "digest": dg}
    s["lastRunAt"] = now_iso
    if res["state"] != "failed":
        s["last"] = {"digest": res["digest"], "facts": res["facts"]}
    entry = {"at": now_iso, "state": res["state"], "text": res["text"], "why": why, "runId": run_id}
    s["history"] = [entry, *(s.get("history") or [])][:HISTORY]
    return res


def run_due(file=DEFAULT_FILE, db=None, now_ms=None, log=RUNS_LOG, dry=False) -> dict:
    file = Path(file)
    now_ms = now_ms if now_ms is not None else time.time() * 1000
    now_iso = _iso(now_ms)
    t = lambda k: _labels().get(k, k)  # noqa: E731
    lock = file.with_suffix(".lock")
    file.parent.mkdir(parents=True, exist_ok=True)
    with open(lock, "w") as lf:
        try:
            fcntl.flock(lf, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return {"ran": [], "skipped": "another helper is running"}
        env = load_envelope(file)
        todo = []
        for s in env["schedules"]:
            d = due_runs(s, now_ms)
            if d and not any(h.get("runId") == d["runId"] for h in s.get("history") or []):
                todo.append((s, d))
        ran = []
        if todo and not dry:
            conn = relate.connect(str(db or DEFAULT_DB), read_only=True)
            for s, d in todo:
                why = f"Caught up on {d['missed'] + 1} missed runs" if d["missed"] else ""
                t0 = time.monotonic()
                with calls.context(agent="schedule", run=d["runId"], purpose=s["target"]["id"]):
                    res = run_one(conn, s, why, d["runId"], now_iso, t)
                    calls.record_local("schedule", int((time.monotonic() - t0) * 1000))
                ran.append({"id": s["id"], "runId": d["runId"], "state": res["state"], "text": res["text"]})
                log.parent.mkdir(exist_ok=True)
                with open(log, "a") as f:
                    f.write(
                        json.dumps({"at": now_iso, "schedule": s["id"], "runId": d["runId"], "state": res["state"]})
                        + "\n"
                    )
            tmp = file.with_suffix(".tmp")
            tmp.write_text(json.dumps(env, indent=2))
            os.replace(tmp, file)
        return {"ran": ran, "due": len(todo), "dry": dry}


def cron_line(file=DEFAULT_FILE) -> str:
    py = sys.executable
    return (
        f"*/15 * * * * cd {R.ROOT} && PYTHONPATH=src {py} -m sovctx.cli run-due --file {file} >> improve/run-due.log 2>&1\n"
        "# macOS: run the same command from a launchd agent with StartInterval 900."
    )


def main(argv) -> int:
    ap = argparse.ArgumentParser(prog="sovctx run-due")
    ap.add_argument("--file", default=os.environ.get("SOVCTX_SCHEDULES", str(DEFAULT_FILE)))
    ap.add_argument("--db", default=None)
    ap.add_argument("--now", default=None, help="ISO time to treat as now (tests, dry checks)")
    ap.add_argument("--dry-run", action="store_true", help="say what is due; run and write nothing")
    ap.add_argument("--print-cron", action="store_true", help="print a cron line; installs nothing")
    a = ap.parse_args(argv)
    if a.print_cron:
        print(cron_line(a.file))
        return 0
    now = _ms(a.now) if a.now else None
    with contextlib.suppress(BrokenPipeError):
        print(json.dumps(run_due(a.file, a.db, now, dry=a.dry_run), indent=2))
    return 0
