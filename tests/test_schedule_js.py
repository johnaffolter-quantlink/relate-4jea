"""The schedule layer: its pure core runs under Node, and the template is wired to inline it."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
node = pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
G = json.loads((ROOT / "ontology/ui-bindings.json").read_text())
LABELS = {x["term"]: x["text"] for x in G["labels"] if x["group"] == "sched"}


def run(js: str):
    pre = f"const s=require('{ROOT}/explorer/schedule.js');const L={json.dumps(LABELS)};const t=k=>L[k]??k;"
    r = subprocess.run(["node", "-e", pre + f"(async()=>{{{js}}})()"], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_placeholder_and_export_are_wired():
    assert "__SCHEDULE_JS__" in (ROOT / "explorer/wasm_template.html").read_text()
    assert "installSchedule();" in (ROOT / "explorer/wasm_template.html").read_text()
    assert "__SCHEDULE_JS__" in (ROOT / "src/sovctx/export.py").read_text()


def test_every_label_the_code_asks_for_exists():
    js = (ROOT / "explorer/schedule.js").read_text()
    import re

    keys = set(re.findall(r"\bT\('([a-z][\w.]*[a-z])'", js))
    missing = {k for k in keys if k not in LABELS}
    assert not missing, missing
    for k in ("read", "compare", "save", "pin", "open"):
        assert f"strip.{k}" in LABELS
    for e in ("once", "day", "weekday", "week", "month"):
        assert f"every.{e}" in LABELS and f"sum.{e}" in LABELS
    for c in ("changed", "always", "quiet"):
        assert f"change.{c}" in LABELS and f"tail.{c}" in LABELS


@node
def test_sentence_for_every_choice():
    out = run(
        "console.log(JSON.stringify(['once','day','weekday','week','month'].map(e=>s.summarize("
        "{every:e,at:'09:00',days:[1,3],dom:2,date:'2027-01-05'},'changed',t))))"
    )
    assert out[0].startswith("Once, on 2027-01-05 at 9:00 AM")
    assert out[1].startswith("Every day at 9:00 AM")
    assert out[3].startswith("Every Mon, Wed at 9:00 AM")
    assert out[4].startswith("On the 2nd of every month")
    assert all(x.endswith("changed.") for x in out)


@node
def test_validation_says_what_to_fix():
    out = run(
        "console.log(JSON.stringify([s.validateRule({every:'week',at:'09:00',days:[]}),"
        "s.validateRule({every:'day',at:'09:07'}),s.validateRule({every:'month',at:'09:00',dom:31}),"
        "s.validateRule({every:'day',at:'09:15'})]))"
    )
    assert [x.get("key") for x in out] == ["err.days", "err.time", "err.dom", None]


@node
def test_next_runs_follow_the_clock_across_dst():
    # America/New_York: clocks jump forward on 2026-03-08, back on 2026-11-01; 09:00 local stays 09:00 local.
    out = run(
        "const z='America/New_York';const r={every:'day',at:'09:00'};"
        "const a=s.nextRuns(r,Date.parse('2026-03-07T15:00:00Z'),3,z).map(m=>new Date(m).toISOString());"
        "const b=s.nextRuns(r,Date.parse('2026-10-31T15:00:00Z'),3,z).map(m=>new Date(m).toISOString());"
        "console.log(JSON.stringify([a,b]))"
    )
    assert out[0] == ["2026-03-08T13:00:00.000Z", "2026-03-09T13:00:00.000Z", "2026-03-10T13:00:00.000Z"]
    assert out[1] == ["2026-11-01T14:00:00.000Z", "2026-11-02T14:00:00.000Z", "2026-11-03T14:00:00.000Z"]


@node
def test_catch_up_runs_once_and_paused_never():
    out = run(
        "const base={id:'s1',rule:{every:'day',at:'09:00'},tz:'UTC',createdAt:'2026-01-01T00:00:00Z'};"
        "const d=s.dueRuns(base,Date.parse('2026-01-05T10:00:00Z'));"
        "const p=s.dueRuns({...base,paused:true},Date.parse('2026-01-05T10:00:00Z'));"
        "const n=s.dueRuns({...base,lastRunAt:'2026-01-05T09:30:00Z'},Date.parse('2026-01-05T10:00:00Z'));"
        "console.log(JSON.stringify([d,p,n]))"
    )
    assert out[0]["missed"] == 4 and out[0]["runId"] == "s1@2026-01-05T09:00:00.000Z"
    assert out[1] is None and out[2] is None


@node
def test_change_is_described_in_words():
    out = run(
        "console.log(JSON.stringify(s.describeChange({dependentsStale:1,dependents:2,supportsStale:0,events:3},{dependentsStale:3,dependents:2,supportsStale:0,events:2},t)))"
    )
    assert "2 more sources changed" in out and "1 fewer events" in out


@node
def test_envelope_drops_what_it_cannot_read():
    out = run(
        "console.log(JSON.stringify([s.validateEnvelope(null),s.validateEnvelope({schema:'other',schedules:[]}),"
        "s.validateEnvelope({schema:s.SCHED_SCHEMA,schedules:[{nope:1}]})]))"
    )
    assert out == [[], [], []]


@node
def test_a_time_skipped_by_the_clock_change_runs_after_the_gap_not_before():
    out = run(
        "const m=s.nextRuns({every:'day',at:'02:30'},Date.parse('2026-03-07T05:00:00Z'),2,'America/New_York');"
        "console.log(JSON.stringify(m.map(x=>new Date(x).toISOString())))"
    )
    assert out[1] == "2026-03-08T07:30:00.000Z"  # 03:30 EDT, an hour after the clock jumped, not 01:30 EST


@node
def test_results_from_the_helper_merge_by_run_id_and_never_twice():
    out = run(
        "const base={id:'a',target:{id:'n'},lastRunAt:'2026-12-01T09:00:00.000Z',history:[{runId:'a@1',at:'2026-12-01T09:00:00.000Z'}],last:{digest:'x'}};"
        "const rem={id:'a',target:{id:'n'},lastRunAt:'2026-12-02T09:00:00.000Z',history:[{runId:'a@1',at:'2026-12-01T09:00:00.000Z'},{runId:'a@2',at:'2026-12-02T09:00:00.000Z'}],last:{digest:'y'}};"
        "const one=s.mergeResults([base],[rem]);const two=s.mergeResults(one.schedules,[rem]);"
        "console.log(JSON.stringify([one.added,one.schedules[0].history.map(h=>h.runId),one.schedules[0].last.digest,two.added,s.mergeResults([base],[{id:'zzz',target:{id:'n'},history:[{runId:'q'}]}]).added]))"
    )
    assert out == [1, ["a@2", "a@1"], "y", 0, 0]
