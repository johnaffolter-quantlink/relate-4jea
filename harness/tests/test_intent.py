import pytest
from sovharness import intent as I

CASES = [
    ("Is Williams v. Lara still good law?", "good_law", {"subject": "opinion:cap:9488519"}),
    ("Can I still rely on 52 S.W.3d 171?", "good_law", {"subject": "opinion:cap:9488519"}),
    ("What changed in Tex. Tax Code 151.052?", "what_changed", {"statute": "statute:Tex. Tax Code § 151.052"}),
    (
        "How likely is C.R.S. 14-10-115 to be amended in the next 12 months?",
        "forecast",
        {"statute": "statute:C.R.S. § 14-10-115"},
    ),
    ("What depends on Tex. Tax Code § 151.051?", "blast_radius", {"statute": "statute:Tex. Tax Code § 151.051"}),
    (
        "As of 2015-01-01, how many decisions relying on C.R.S. § 14-10-115 were outdated?",
        "as_of",
        {"date": "2015-01-01"},
    ),
    ("What should I review first in law?", "review_queue", {"domain": "law"}),
    ("How exposed is Texas?", "jurisdiction", {"state": "TX"}),
    ("Should I sue my landlord?", "out_of_scope", {}),
    ("What changed recently?", "unclear", {}),
]


@pytest.mark.parametrize("text,want,slots", CASES)
def test_classify_and_verify(conn, text, want, slots):
    r = I.ask(conn, text)
    assert r["intent"] == want, r["why"]
    for k, v in slots.items():
        assert r["slots"].get(k) == v
    assert r["aligned"], r["problems"]


def test_verify_catches_dropped_staleness(conn):
    p = I.classify(conn, "Is Williams v. Lara still good law?")
    ans = I.execute(conn, I.plan(p))
    for s in ans["supports"]:
        s.pop("last_amended")
    assert any("staleness not stated" in x for x in I.verify(conn, p, ans))


def test_verify_catches_off_target_and_fake_ids(conn):
    p = I.classify(conn, "What changed in Tex. Tax Code 151.052?")
    ans = I.execute(conn, I.plan(p))
    ans["statute"] = "statute:Tex. Tax Code § 151.051"
    assert any(x.startswith("off-target") for x in I.verify(conn, p, ans))
    ans["statute"] = "statute:Tex. Tax Code § 999.999"
    assert any(x.startswith("cites unknown id") for x in I.verify(conn, p, ans))


def test_verify_catches_missing_field(conn):
    p = I.classify(conn, "How likely is C.R.S. 14-10-115 to be amended in the next 12 months?")
    ans = I.execute(conn, I.plan(p))
    del ans["model_note"]
    assert "missing: model_note" in I.verify(conn, p, ans)


def test_out_of_scope_gives_no_graph_facts(conn):
    r = I.ask(conn, "Should I sue my landlord?")
    assert set(r["answer"]) == {"notice"}


def test_verify_text(conn):
    r = I.ask(conn, "Is Williams v. Lara still good law?")
    good = "Williams v. Lara rests on Tex. Tax Code § 151.052, amended 2001-09-01 after the decision; re-check before citing."
    assert I.verify_text(r["facts"], good) == []
    bad = "Williams v. Lara is a Texas case about taxes."
    assert I.verify_text(r["facts"], bad)
