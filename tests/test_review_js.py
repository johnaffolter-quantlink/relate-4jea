"""The review board: its data (sovctx.reason.queue) and its pure core (explorer/review.js under Node)."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from sovctx import reason

ROOT = Path(__file__).resolve().parent.parent

ITEM = {
    "text": "t",
    "label": "Opinion",
    "domain": "law",
    "rule": "R1 stale-support",
    "basis": "corpus-history",
    "lag_days": 5,
    "support": "s",
    "disputed": False,
    "last_disposition": None,
    "model_proposal": None,
}


def item(subject, strength, **kw):
    return {**ITEM, "subject": subject, "strength": strength, **kw}


def fake(monkeypatch, items, dispositions=()):
    monkeypatch.setattr(
        reason, "agenda", lambda conn, domain=None, limit=20: {"open": len(items), "settled": 0, "items": items}
    )
    monkeypatch.setattr(reason, "_dispositions", lambda conn, target=None: list(dispositions))


def test_cards_land_in_the_right_column(monkeypatch):
    prop = {"verdict": "needs-info", "author": "model:decide:x", "reason": "why", "at": "2026-12-01"}
    fake(
        monkeypatch,
        [
            item("a", 1.0),
            item("b", 0.7, last_disposition=prop, model_proposal=prop),
            item("c", 0.5),
            item("d", 0.95, disputed=True),
        ],
        [{"target": "z", "verdict": "dismissed", "author": "ann", "reason": "old", "at": "2026-12-02"}],
    )
    b = reason.queue(None, leases=[{"target": "c", "agent": "agent-a", "intent": "checking"}])
    ids = {c["id"]: [k["id"] for k in c["cards"]] for c in b["columns"]}
    assert ids == {"new": ["a"], "looking": ["b", "d"], "claimed": ["c"], "settled": ["z"]}
    card = {k["id"]: k for c in b["columns"] for k in c["cards"]}
    assert card["a"]["word"] == "strong" and card["b"]["word"] == "medium" and card["c"]["word"] == "weak"
    assert card["c"]["who"] == "agent-a" and card["d"]["state"] == "disputed" and card["z"]["state"] == "dismissed"


def test_columns_are_paged_and_counted(monkeypatch):
    fake(monkeypatch, [item(f"n{i}", 1.0) for i in range(7)])
    col = reason.queue(None, per_column=3)["columns"][0]
    assert (col["count"], len(col["cards"]), col["more"]) == (7, 3, 4)


node = shutil.which("node")


def run(expr):
    js = f"const m=require('{ROOT}/explorer/review.js');console.log(JSON.stringify({expr}))"
    return json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)


@pytest.mark.skipif(node is None, reason="node not installed")
def test_pure_core():
    cards = [
        {"id": "a", "text": "Alpha", "domain": "law", "basis": "x", "who": "", "note": ""},
        {"id": "b", "text": "Beta", "domain": "tax", "basis": "y", "who": "ann", "note": ""},
    ]
    assert run(f"m.filterCards({json.dumps(cards)},{{q:'ANN'}}).map(c=>c.id)") == ["b"]
    assert run(f"m.filterCards({json.dumps(cards)},{{domain:'law'}}).map(c=>c.id)") == ["a"]
    assert run(f"m.domainsOf([{{cards:{json.dumps(cards)}}}])") == ["law", "tax"]
    assert run("[m.stepTab(3,'ArrowRight',4),m.stepTab(0,'ArrowLeft',4),m.stepTab(1,'End',4),m.stepTab(1,'x',4)]") == [
        0,
        3,
        3,
        None,
    ]
    assert run("[m.ageKey({lag_days:null}).key,m.ageKey({lag_days:4}).v.n]") == ["age.none", 4]


def test_entry_points_and_the_built_page_are_connected():
    assert "SOV.openReview" in (ROOT / "explorer" / "workspace.js").read_text()
    assert "'openReview'" in (ROOT / "explorer" / "schedule.js").read_text()  # the shared switcher lists it
    page = (ROOT / "explorer" / "standalone.html").read_text()
    assert (
        "installReview(REVIEW_BOARD)" in page
        and "function installReview(board)" in page
        and "const REVIEW_BOARD={" in page
    )
