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
    assert "Verdict: lost-footing (strength 1.0)" in t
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
