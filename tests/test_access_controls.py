"""Pause / resume an agent and approve / decline a waiting run: the only writes the Agents screen asks for.

Writes go through sovctx.controls (CLI `sovctx control ...`) to two fixed files, never through the page. Each write is checked here:
a name or id that is not plain, a resume with no positive amount, a decision on a run that is not waiting, a second decision.
"""

import json

import pytest

from sovctx import controls


@pytest.fixture
def files(tmp_path):
    b = tmp_path / "budgets.json"
    b.write_text(json.dumps({"schema": "s", "default": None, "agents": {"decide": 2.5, "schedule": 0}}))
    log = tmp_path / "runs.jsonl"
    rows = [
        {"at": "2026-12-01T09:00:00Z", "schedule": "s1", "runId": "s1@2026-12-01T09:00:00.000Z", "state": "first"},
        {"at": "2026-12-02T09:00:00Z", "schedule": "s1", "runId": "s1@2026-12-02T09:00:00.000Z", "state": "changed"},
        {"at": "2026-12-03T09:00:00Z", "schedule": "s1", "runId": "s1@2026-12-03T09:00:00.000Z", "state": "changed"},
    ]
    log.write_text("".join(json.dumps(r) + "\n" for r in rows))
    return b, log


def test_pause_sets_the_budget_to_zero_and_keeps_the_rest(files):
    b, _ = files
    out = controls.pause("decide", path=b)
    assert out == {"agent": "decide", "was": 2.5, "now": 0.0}
    t = json.loads(b.read_text())
    assert t["agents"] == {"decide": 0, "schedule": 0} and t["schema"] == "s" and t["default"] is None
    assert controls.pause("newbie", path=b)["was"] is None and json.loads(b.read_text())["agents"]["newbie"] == 0


@pytest.mark.parametrize("bad", ["", "../x", "a b", "A", "x" * 65, "decide;rm"])
def test_agent_names_must_be_plain(files, bad):
    with pytest.raises(controls.ControlError):
        controls.pause(bad, path=files[0])


@pytest.mark.parametrize("usd", [0, -1, float("nan"), float("inf"), 1e9])
def test_resume_needs_a_real_positive_amount(files, usd):
    with pytest.raises(controls.ControlError):
        controls.resume("decide", usd, path=files[0])
    assert json.loads(files[0].read_text())["agents"]["decide"] == 2.5


def test_resume_says_when_the_shared_cap_still_holds_it_local(files, monkeypatch):
    monkeypatch.setattr(controls.calls, "cap_usd", lambda: 0.0)
    out = controls.resume("schedule", 3, path=files[0])
    assert out["now"] == 3.0 and out["still_local"] is True
    monkeypatch.setattr(controls.calls, "cap_usd", lambda: 10.0)
    assert controls.resume("schedule", 3, path=files[0])["still_local"] is False


def test_only_a_changed_run_with_no_decision_is_waiting(files):
    _, log = files
    assert [r["runId"] for r in controls.waiting(log)] == ["s1@2026-12-02T09:00:00.000Z", "s1@2026-12-03T09:00:00.000Z"]
    controls.decide("s1@2026-12-02T09:00:00.000Z", "approved", by="ann", note="ok", log=log, now="2026-12-04T00:00:00Z")
    assert [r["runId"] for r in controls.waiting(log)] == ["s1@2026-12-03T09:00:00.000Z"]
    states = controls.run_states(log)
    assert states["s1@2026-12-02T09:00:00.000Z"] == "approved" and states["s1@2026-12-03T09:00:00.000Z"] == "waiting"
    assert states["s1@2026-12-01T09:00:00.000Z"] == ""  # a first look needs no decision


def test_a_decision_is_one_appended_line_and_cannot_be_repeated(files):
    _, log = files
    before = log.read_text()
    rec = controls.decide(
        "s1@2026-12-03T09:00:00.000Z", "declined", by="ann", note="not yet", log=log, now="2026-12-04T00:00:00Z"
    )
    after = log.read_text()
    assert after.startswith(before) and after.count("\n") == before.count("\n") + 1
    assert json.loads(after.splitlines()[-1]) == rec and rec["kind"] == "decision" and rec["decision"] == "declined"
    with pytest.raises(controls.ControlError):
        controls.decide("s1@2026-12-03T09:00:00.000Z", "approved", by="ann", log=log)


@pytest.mark.parametrize("run", ["s1@2026-12-01T09:00:00.000Z", "nope", "../../etc", ""])
def test_a_run_that_is_not_waiting_cannot_be_decided(files, run):
    with pytest.raises(controls.ControlError):
        controls.decide(run, "approved", by="ann", log=files[1])


def test_decision_word_and_author_are_checked(files):
    with pytest.raises(controls.ControlError):
        controls.decide("s1@2026-12-03T09:00:00.000Z", "maybe", by="ann", log=files[1])
    with pytest.raises(controls.ControlError):
        controls.decide("s1@2026-12-03T09:00:00.000Z", "approved", by="", log=files[1])


def test_the_command_line_writes_only_what_it_says(files, monkeypatch, capsys):
    b, log = files
    monkeypatch.setattr(controls.calls, "BUDGETS", b)
    monkeypatch.setattr(controls, "RUNS_LOG", log)
    assert controls.main(["pause", "decide"]) == 0
    assert controls.main(["approve", "s1@2026-12-02T09:00:00.000Z", "--by", "ann"]) == 0
    assert (
        controls.main(["approve", "s1@2026-12-02T09:00:00.000Z", "--by", "ann"]) == 2
    )  # already decided: no second line
    capsys.readouterr()
    assert controls.main(["waiting"]) == 0
    out = capsys.readouterr().out
    assert "s1@2026-12-03T09:00:00.000Z" in out and "s1@2026-12-02T09:00:00.000Z" not in out
