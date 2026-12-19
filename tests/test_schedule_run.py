"""The closed-page helper: same rules and digest as the page, idempotent, locked, read-only."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from sovctx import schedule_run as sr

ROOT = Path(__file__).resolve().parents[1]
node = pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
ID = "opinion:cap:9488519"


def js(code):
    r = subprocess.run(
        ["node", "-e", f"const s=require('{ROOT}/explorer/schedule.js');{code}"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


RULES = [
    ({"every": "day", "at": "09:00"}, "2026-03-07T15:00:00Z"),
    ({"every": "day", "at": "02:30"}, "2026-03-07T05:00:00Z"),  # skipped by the spring change
    ({"every": "day", "at": "01:30"}, "2026-10-31T12:00:00Z"),  # repeated by the autumn change
    ({"every": "weekday", "at": "17:45"}, "2026-12-18T23:00:00Z"),
    ({"every": "week", "days": [0, 3], "at": "06:15"}, "2026-12-01T00:00:00Z"),
    ({"every": "month", "dom": 28, "at": "23:45"}, "2027-02-01T00:00:00Z"),
    ({"every": "once", "date": "2026-11-01", "at": "01:30"}, "2026-10-01T00:00:00Z"),
]


@node
@pytest.mark.parametrize("rule,frm", RULES)
@pytest.mark.parametrize("tz", ["America/New_York", "UTC", "Asia/Kolkata", "Australia/Sydney"])
def test_next_runs_match_the_page_exactly(rule, frm, tz):
    from datetime import datetime

    ms = int(datetime.fromisoformat(frm.replace("Z", "+00:00")).timestamp() * 1000)
    theirs = js(f"console.log(JSON.stringify(s.nextRuns({json.dumps(rule)},{ms},5,{json.dumps(tz)})))")
    assert sr.next_runs(rule, ms, 5, tz) == theirs


@node
def test_catch_up_matches_the_page():
    s = {
        "id": "s1",
        "rule": {"every": "day", "at": "09:00"},
        "tz": "America/New_York",
        "createdAt": "2026-03-01T00:00:00Z",
    }
    now = 1773000000000
    theirs = js(f"console.log(JSON.stringify(s.dueRuns({json.dumps(s)},{now})))")
    mine = sr.due_runs(s, now)
    assert mine == theirs and mine["missed"] > 0
    assert sr.due_runs({**s, "paused": True}, now) is None


def test_digest_is_sha256_of_canonical_json():
    f = {"label": "Opinion", "supports": 2, "supportsStale": 1, "dependents": 3, "dependentsStale": 0, "events": 4}
    expected = js(
        "const {sovDigest,canonicalJson}=require('" + str(ROOT) + "/explorer/workspace.js');"
        f"sovDigest(canonicalJson({json.dumps(f)})).then(d=>console.log(JSON.stringify(d)))"
    )
    assert sr.digest(f) == expected


def sched(**kw):
    return {
        "id": "s1",
        "target": {"kind": "node", "id": ID},
        "rule": {"every": "day", "at": "09:00"},
        "onChange": "changed",
        "sink": "list",
        "tz": "UTC",
        "createdAt": "2026-12-01T00:00:00Z",
        "paused": False,
        "history": [],
        **kw,
    }


def write(path, *s):
    path.write_text(json.dumps({"schema": sr.SCHEMA, "schedules": list(s)}))


def test_runs_once_then_is_idempotent(tmp_path):
    f, log = tmp_path / "s.json", tmp_path / "runs.jsonl"
    write(f, sched())
    now = sr._ms("2026-12-05T10:00:00Z")
    a = sr.run_due(f, now_ms=now, log=log)
    assert [r["state"] for r in a["ran"]] == ["first"]
    b = sr.run_due(f, now_ms=now, log=log)
    assert b["ran"] == []  # same window: already recorded under its run id
    saved = json.loads(f.read_text())["schedules"][0]
    assert saved["last"]["digest"].startswith("sha256:") and "Caught up" in saved["history"][0]["why"]
    assert len(log.read_text().splitlines()) == 1


def test_second_window_sees_no_change(tmp_path):
    f, log = tmp_path / "s.json", tmp_path / "runs.jsonl"
    write(f, sched())
    sr.run_due(f, now_ms=sr._ms("2026-12-05T10:00:00Z"), log=log)
    r = sr.run_due(f, now_ms=sr._ms("2026-12-06T10:00:00Z"), log=log)
    assert [x["state"] for x in r["ran"]] == ["same"]


def test_a_changed_digest_is_reported_in_words(tmp_path):
    f, log = tmp_path / "s.json", tmp_path / "runs.jsonl"
    facts = {"label": "Opinion", "supports": 1, "supportsStale": 0, "dependents": 0, "dependentsStale": 0, "events": 0}
    write(f, sched(last={"digest": sr.digest(facts), "facts": facts}, lastRunAt="2026-12-04T09:00:00.000Z"))
    r = sr.run_due(f, now_ms=sr._ms("2026-12-05T10:00:00Z"), log=log)["ran"][0]
    assert r["state"] == "changed" and r["text"] and "{n}" not in r["text"]


def test_paused_missing_and_invalid_are_left_alone(tmp_path):
    f, log = tmp_path / "s.json", tmp_path / "runs.jsonl"
    write(f, sched(paused=True), sched(id="s2", target={"kind": "node", "id": "nope:1"}), {"id": "bad"})
    r = sr.run_due(f, now_ms=sr._ms("2026-12-05T10:00:00Z"), log=log)
    assert [x["state"] for x in r["ran"]] == ["failed"]
    ids = [s["id"] for s in json.loads(f.read_text())["schedules"]]
    assert ids == ["s1", "s2"]  # the invalid entry is dropped, the paused one is kept untouched


def test_dry_run_writes_nothing(tmp_path):
    f, log = tmp_path / "s.json", tmp_path / "runs.jsonl"
    write(f, sched())
    before = f.read_text()
    r = sr.run_due(f, now_ms=sr._ms("2026-12-05T10:00:00Z"), log=log, dry=True)
    assert r["due"] == 1 and f.read_text() == before and not log.exists()


def test_a_second_helper_backs_off(tmp_path):
    import fcntl

    f = tmp_path / "s.json"
    write(f, sched())
    with open(f.with_suffix(".lock"), "w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        assert "another helper" in sr.run_due(f, now_ms=sr._ms("2026-12-05T10:00:00Z"), log=tmp_path / "l")["skipped"]


def test_print_cron_installs_nothing(tmp_path, capsys):
    assert sr.main(["--print-cron", "--file", str(tmp_path / "s.json")]) == 0
    assert "run-due" in capsys.readouterr().out and not (tmp_path / "s.json").exists()
