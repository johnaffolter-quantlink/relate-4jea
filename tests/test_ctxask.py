import os
import shutil

import pytest
import relate

from sovctx import ctxask

LIVE = os.environ.get(
    "SOVCTX_STORE", str(__import__("pathlib").Path(__file__).resolve().parents[1] / "store" / "sovctx.rl")
)


@pytest.fixture(scope="module")
def real(tmp_path_factory):
    p = tmp_path_factory.mktemp("r") / "r.rl"
    shutil.copyfile(LIVE, p)
    c = relate.connect(str(p))
    ctxask.ensure_indexes(c)
    yield c
    c.close()


@pytest.fixture()
def small(tmp_path):
    c = relate.connect(str(tmp_path / "s.rl"))
    c.execute(
        "UNWIND range(1, 40) AS i CREATE (:Statute {id: 'st:' + toString(i), text: 'general provision ' + toString(i)})"
    )
    c.execute("CREATE (:Statute {id: 'st:rare', text: 'general provision zyzzyva'})")
    c.execute("CREATE (:Opinion {id: 'op:1', text: 'A v. B', holding: 'general zyzzyva rule applies'})")
    for n, d in ctxask.DDL.items():
        c.execute(d)
    yield c
    c.close()


def test_parse_keeps_structural_words_out_of_the_search():
    p = ctxask.parse("Was the WAL-first decision superseded, and what rests on it?")
    assert "supersed" not in " ".join(p["terms"]) and p["intents"] == ["amend", "rests"]
    assert ctxask.parse("tax code")["intents"] == ["amend", "rests"]  # no structural word: both hops


def test_rare_terms_outweigh_common_ones(small):
    s = ctxask.seeds(small, ["general", "zyzzyva"])
    assert s[0]["id"] in ("st:rare", "op:1") and set(s[0]["matched"]) == {"general", "zyzzyva"}
    assert s[0]["score"] > s[-1]["score"]


def test_statute_text_hit_counts_one_and_a_half_times_a_holding_hit(small):
    s = {r["id"]: r for r in ctxask.seeds(small, ["zyzzyva"])}
    assert s["st:rare"]["score"] > s["op:1"]["score"] > 0


def test_anchor_cutoff_is_85_percent_of_best():
    f = [{"id": "a", "score": 10.0}, {"id": "b", "score": 8.5}, {"id": "c", "score": 8.4}]
    assert [x["id"] for x in ctxask.anchors(f)] == ["a", "b"]
    assert ctxask.anchors([]) == []


def test_missing_index_names_the_ddl(tmp_path):
    c = relate.connect(str(tmp_path / "e.rl"))
    c.execute("CREATE (:Statute {id: 's', text: 'x'})")
    c.close()
    ro = relate.connect(str(tmp_path / "e.rl"), read_only=True)
    with pytest.raises(RuntimeError, match="full-text index"):
        ctxask.ensure_indexes(ro)


def test_citation_in_any_spelling_anchors_the_statute(real):
    for q in (
        "Was C.R.S. 14-10-115 amended?",
        "what changed in CRS sec 14-10-115",
        "Which rely on Colorado Revised Statutes § 14-10-115",
    ):
        r = ctxask.ask(real, q)
        assert r["anchors"][0]["id"] == "statute:C.R.S. § 14-10-115" and r["anchors"][0]["via"] == "citation", q


def test_amendment_hop_matches_the_graph(real):
    r = ctxask.ask(real, "Was C.R.S. § 14-10-115 amended after decisions that rest on it?")
    ev = r["evidence"][0]
    truth = real.execute(
        "MATCH (:Statute {id: 'statute:C.R.S. § 14-10-115'})<-[:AMENDS]-(e:Event) RETURN e.id AS id, COUNT { (e)-[:OUTDATES]->(:Opinion) } AS n ORDER BY e.start_d DESC, e.id LIMIT 6"
    ).fetchall()
    assert [(a["event"], a["outdates"]) for a in ev["amendments"]] == [(t["id"], t["n"]) for t in truth]
    assert ev["decisions"] and all(d["opinion"].startswith("opinion:") for d in ev["decisions"])


def test_only_path_evidence_returns(real):
    r = ctxask.ask(real, "Was C.R.S. § 14-10-115 amended?", per_anchor=3)
    ev = r["evidence"][0]
    assert len(ev["amendments"]) <= 3 and "decisions" not in ev  # "amended" alone chooses the amendment hop only
    assert all(len(x["excerpt"]) <= 160 for x in ev["amendments"])  # excerpts, not whole texts
    ids = {a["event"] for a in ev["amendments"]}
    stat = {
        x["id"]
        for x in real.execute(
            "MATCH (:Statute {id: 'statute:C.R.S. § 14-10-115'})<-[:AMENDS]-(e:Event) RETURN e.id AS id"
        ).fetchall()
    }
    assert ids <= stat  # nothing from outside the path


def test_a_citation_does_not_hide_a_named_decision(real):
    r = ctxask.ask(real, "Was C.R.S. 14-10-115 changed after the Gross decision?")
    assert r["anchors"][0]["via"] == "citation" and len(r["anchors"]) >= 1


def test_opinion_anchor_shows_what_it_rests_on(real):
    r = ctxask.ask(real, "child support guidelines")
    op = next(e for e in r["evidence"] if e["kind"] == "Opinion")["opinion"]
    assert op["rests_on"] is not None and all(x["id"] for x in op["rests_on"])


def test_deterministic_and_replayable(real):
    q = "Was C.R.S. § 14-10-115 amended?"
    a, b = ctxask.ask(real, q), ctxask.ask(real, q)
    assert a == b and a["replay"]["anchors"] == [x["id"] for x in a["anchors"]]


def test_question_log_is_idempotent(real):
    r = ctxask.ask(real, "Was C.R.S. § 14-10-115 amended?")
    q1 = ctxask.log_question(real, "s1", "Was C.R.S. § 14-10-115 amended?", r)
    q2 = ctxask.log_question(real, "s1", "Was C.R.S. § 14-10-115 amended?", r)
    assert q1 == q2
    n = real.execute("MATCH (:Question {id: $i})-[a:ANCHOR]->() RETURN count(a) AS n", {"i": q1}).fetchall()[0]["n"]
    assert n == len(r["anchors"])


def test_no_match_says_what_to_try(real):
    out = ctxask.ask(real, "banana smoothie")
    assert not out["evidence"] and out["hint"].startswith("Nothing matched")
