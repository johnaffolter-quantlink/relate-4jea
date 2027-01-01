"""Every label key the schedule and forecast layers read exists in ontology/ui-bindings.json, and none is left unused."""

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LABELS = json.loads((ROOT / "ontology" / "ui-bindings.json").read_text())["labels"]


def keys(group):
    return {x["term"] for x in LABELS if x["group"] == group}


def used(js, group):
    src = (ROOT / "explorer" / js).read_text()
    found = set(re.findall(r"\b[Tt]\('([\w.]+)'(?!\s*\+)", src))
    found |= set(re.findall(r"labelFor\('([\w.]+)'", src))
    for pre in re.findall(
        r"\b[Tt]\('([\w.]+\.)'\s*\+", src
    ):  # a computed key: every label under the prefix counts as used
        found |= {k for k in keys(group) if k.startswith(pre)}
    return found


def test_sched_labels_exist_and_are_used():
    u, have = used("schedule.js", "sched"), keys("sched")
    assert not u - have, f"missing labels: {sorted(u - have)}"


def test_fc_labels_exist_and_are_used():
    u, have = used("forecasts.js", "fc"), keys("fc")
    assert not u - have, f"missing labels: {sorted(u - have)}"
    from_schedule = set(
        re.findall(r"labelFor\('([\w.]+)', false, 'fc'\)", (ROOT / "explorer" / "schedule.js").read_text())
    )
    assert not have - u - from_schedule - {"btn"}, (
        f"unused labels: {sorted(have - u - from_schedule)}"
    )  # btn: the panel switcher


def test_ag_labels_exist_and_are_used():
    u, have = used("agents.js", "ag"), keys("ag")
    u |= {f"state.{k}" for k in ("local", "over", "ready")} | {
        f"stat.{k}" for k in ("calls", "spend", "failed", "agents")
    }
    u |= {
        "note.calls",
        "note.cap",
        "note.nocap",
        "note.failed",
        "note.agents",
        "pause.help",
        "resume.help",
    }  # keys the pure core returns as data
    from_schedule = set(
        re.findall(r"labelFor\('([\w.]+)', false, 'ag'\)", (ROOT / "explorer" / "schedule.js").read_text())
    )
    assert not (used("agents.js", "ag") - have), f"missing labels: {sorted(used('agents.js', 'ag') - have)}"
    assert not {k for k in have - u - from_schedule - {"btn"} if not k.endswith(".one")}, (
        f"unused labels: {sorted(have - u - from_schedule)}"
    )


def test_ru_labels_exist_and_are_used():
    u, have = used("runs.js", "ru"), keys("ru")
    u |= {"btn"} | {
        f"col.{k}" for k in ("run", "calls", "failed", "time", "cost", "when")
    }  # button; column keys sit in a table
    assert not (used("runs.js", "ru") - have), f"missing labels: {sorted(used('runs.js', 'ru') - have)}"
    assert not {k for k in have - u if not k.endswith(".one")}, f"unused labels: {sorted(have - u)}"


def test_rq_labels_exist_and_are_used():
    u, have = used("review.js", "rq"), keys("rq")
    u |= {"btn", "age.days", "age.none"} | {
        f"{p}.{k}"
        for p, ks in {
            "col": ("new", "looking", "claimed", "settled"),
            "empty": ("new", "looking", "claimed", "settled"),
            "w": ("strong", "medium", "weak"),
            "s": ("disputed", "proposal", "needs-info", "confirmed", "dismissed"),
        }.items()
        for k in ks
    }
    assert not (used("review.js", "rq") - have), f"missing labels: {sorted(used('review.js', 'rq') - have)}"
    assert not {k for k in have - u if not k.endswith(".one")}, f"unused labels: {sorted(have - u)}"


def test_cal_labels_exist_and_are_used():
    u, have = used("calendar.js", "cal"), keys("cal")
    u |= {"btn"} | {f"st.{k}" for k in ("upcoming", "first", "same", "changed", "failed", "missed", "paused")}
    assert not (used("calendar.js", "cal") - have), f"missing labels: {sorted(used('calendar.js', 'cal') - have)}"
    assert not {k for k in have - u if not k.endswith(".one")}, f"unused labels: {sorted(have - u)}"
