"""Belief is record time: a verdict is visible from the moment it was recorded, never earlier, and nothing is deleted."""

import json
import subprocess
import sys

ID = "statute:Tex. Tax Code § 151.051"


def run(db, *args):
    r = subprocess.run(
        [sys.executable, "-m", "sovctx.cli", "--db", str(db), *args], capture_output=True, text=True, check=True
    )
    return json.loads(r.stdout)


def test_belief_follows_record_time_not_now(tmp_path):
    db = tmp_path / "t.rl"
    subprocess.run([sys.executable, "-m", "sovctx.cli", "init", str(db)], capture_output=True, check=True)
    run(db, "review", ID, "needs-info", "notice filed", "--author", "a", "--at", "2026-01-05")
    run(db, "review", ID, "confirmed", "text governs", "--author", "b", "--at", "2026-02-01")
    states = {d: run(db, "believed", ID, d)["state"] for d in ("2026-01-01", "2026-01-20", "2026-03-01")}
    assert states == {"2026-01-01": "no-verdict", "2026-01-20": "needs-info", "2026-03-01": "confirmed"}
    assert len(run(db, "believed", ID, "2026-01-01")["learned_later"]) == 2
    assert [r["verdict"] for r in run(db, "belief-trail", ID)["trail"]] == ["needs-info", "confirmed"]
