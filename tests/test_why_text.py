"""`sovctx why --mode table` prints a proof a person can read: verdict, path and the dated reason."""

from sovctx.cli import why_text


def test_why_text_reads_as_a_proof():
    w = {
        "node": {"id": "opinion:x", "label": "Opinion", "text": "A v. B (2001)", "domain": "law"},
        "verdict": "lost-footing",
        "strength": 1.0,
        "derivations": [
            {
                "rule": "R1 stale-support",
                "hops": 0,
                "basis": "corpus-history",
                "premises": [
                    {
                        "edge": "opinion:x -RESTS_ON-> statute:s",
                        "stale": True,
                        "reason": "s amended 2001-09-01, after the 2001-06-28 decision",
                    },
                    {"event": "event:s:2001-09-01", "source": "corpus-history", "lag_days": 65},
                ],
            }
        ],
    }
    t = why_text(w)
    assert t.splitlines()[0] == "A v. B (2001)  [Opinion, law]"
    assert "Verdict: lost footing (evidence strength 1.0)" in t
    assert "path    opinion:x -RESTS_ON-> statute:s" in t
    assert "reason  s amended 2001-09-01, after the 2001-06-28 decision" in t
    assert "65 days later" in t


def test_why_text_says_when_nothing_fires():
    t = why_text(
        {
            "node": {"id": "n", "label": "Opinion", "text": "C v. D", "domain": "law"},
            "verdict": "ok",
            "strength": 0,
            "derivations": [],
        }
    )
    assert "No rule fires" in t


def test_agenda_text_is_a_short_table():
    from sovctx.cli import agenda_text

    items = [
        {
            "subject": f"opinion:{i}",
            "text": f"Case {i} v. State",
            "support": "statute:Tex. Tax Code § 151.052",
            "changed_on": "2001-09-01",
            "lag_days": 65,
            "rule": "R1 stale-support",
            "strength": 1.0,
            "premises": [{"edge": "x", "reason": "long text that must not be printed"}],
        }
        for i in range(30)
    ]
    t = agenda_text({"open": 30, "items": items}, 10)
    lines = t.splitlines()
    assert lines[0].startswith("Review first: 10 of 30 open flags, decisions that interpret the amended statute first")
    head = ["#", "subject", "id", "rests", "on", "reads", "changed", "on", "lag", "days", "rule", "strength"]
    assert lines[1].split() == head
    assert len(lines) == 2 + 10 + 3
    assert "Tex. Tax Code § 151.052" in lines[2] and "2001-09-01" in lines[2] and "65" in lines[2]
    assert "long text" not in t
    assert "sovctx why opinion:0" in t and "--mode json" in t


def test_agenda_defaults_to_table_and_json_on_request(capsys):
    from pathlib import Path

    import pytest

    from sovctx.cli import main

    db = Path(__file__).resolve().parents[1] / "store" / "sovctx.rl"
    if not db.exists():
        pytest.skip("committed store not present")
    assert main(["--db", str(db), "agenda", "--domain", "law"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("Review first: 10 of 291 open flags") and len(out) < 4000
    assert main(["--db", str(db), "agenda", "--domain", "law", "--limit", "2", "--mode", "json"]) == 0
    import json

    assert len(json.loads(capsys.readouterr().out)["items"]) == 2
