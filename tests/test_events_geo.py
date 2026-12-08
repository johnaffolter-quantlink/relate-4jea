"""Events, alignment, GEOID, QPP and typed values. Pure functions run without a store; graph checks share one hash-embedded store."""

import json
import os
import sys
from pathlib import Path

import pytest
import relate

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))
os.environ.setdefault("SOVCTX_EMBED", "hash")
import make_authority  # noqa: E402

from sovctx import align, ingest  # noqa: E402
from sovctx import queries as q
from sovctx.events_geo import _months_before, _span  # noqa: E402


@pytest.fixture(scope="module")
def conn(tmp_path_factory):
    c = relate.connect(str(tmp_path_factory.mktemp("db") / "g.rl"))
    ingest.load(ingest.parse_corpus(ROOT / "corpus"), c)
    yield c
    c.close()


# ---- alignment
@pytest.mark.parametrize(
    "a,b",
    [
        ("Texas Tax Code sec. 151.051(b)", "Tex. Tax Code § 151.051"),
        ("26 USC 3402", "26 U.S.C. § 3402(a)"),
        ("IRC 3402", "I.R.C. § 3402"),
        ("Colorado Revised Statutes 39-26-105", "C.R.S. § 39-26-105(1)(b)"),
    ],
)
def test_spelling_variants_share_a_key(a, b):
    assert align.canon_key(a) == align.canon_key(b) is not None


def test_key_format_matches_corpus_ids():
    assert align.canon_key("Tex. Tax Code § 151.051") == "stat:US-TX/tax/151.051"
    assert align.canon_key("26 U.S.C. § 3402") == "usc:26/3402"
    assert align.canon_key("not a citation") is None


def test_jurisdiction_of_prefix():
    assert [
        align.jurisdiction_of(c)
        for c in ("Tex. Penal Code § 49.04", "C.R.S. § 18-1-405", "Cal. Penal Code § 17", "26 U.S.C. § 1")
    ] == ["US-TX", "US-CO", "US-CA", "US"]


def test_aliases_all_resolve_to_own_key():
    cite = "Tex. Tax Code § 151.051"
    keys = {align.canon_key(a) for a in align.aliases(cite)}
    assert keys == {align.canon_key(cite)}


def test_resolve_reports_unknown_and_known(conn):
    assert q.resolve(conn, "IRC 3402")["matched"] and q.resolve(conn, "IRC 3402")["authority"] == "usc:26/3402"
    r = q.resolve(conn, "Tex. Tax Code § 999.999")
    assert not r["matched"] and "not in this graph" in r["reason"]
    assert not q.resolve(conn, "banana")["matched"]


def test_alignment_is_not_overclaimed(conn):
    rep = q.align_report(conn)["by_jurisdiction"]["rows"]
    assert all(r["aligned"] <= r["statutes"] for r in rep) and sum(r["unaligned"] for r in rep) > 0


# ---- event extraction
def test_texas_history_gives_day_precision():
    ev = make_authority.events_from(
        {
            "history": [
                "Acts 1981, ch. 389, eff. Jan. 1, 1982. Amended by Acts 1993, ch. 486, Sec. 2.01, eff. Sept. 1, 1994.",
                "Acts 2013, 83rd Leg., R.S., Ch. 431, eff. June 14, 2013.",
            ]
        }
    )
    assert {"1982-01-01", "1994-09-01", "2013-06-14"} <= {e["at"] for e in ev} and all(e["evidence"] for e in ev)


def test_colorado_notes_year_and_day():
    ev = make_authority.events_from(
        {
            "notes": [
                "Source: L. 2009: (1)(f) added, effective February 26. L. 2024: IP(1) amended, (SB 24-025), effective July 1, 2025. L. 2003: amended, p. 2."
            ]
        }
    )
    got = {e["at"]: e["precision"] for e in ev}
    assert got["2009-02-26"] == "day" and got["2025-07-01"] == "day" and got["2003"] == "year"


def test_span_precision_and_months():
    assert (
        _span("2013") == ("year", "2013-01-01", "2013-12-31")
        and _span("2024-02")[2] == "2024-02-29"
        and _span("2013-06-14")[0] == "day"
    )
    assert str(_months_before(__import__("datetime").date(2026, 11, 20), 24)) == "2024-11-20"


# ---- graph: events, OUTDATES, review
def test_events_ordered_and_chained(conn):
    ev = q.timeline(conn, "Colorado Revised Statutes 39-26-105")["events"]["rows"]
    ats = [e["at"] for e in ev]
    assert ats == sorted(ats) and len(ats) >= 5 and ev[0]["after"] is None and ev[1]["after"] == ev[0]["at"]


def test_outdates_only_decisions_before_event(conn):
    bad = q.run(
        conn,
        "MATCH (e:Event)-[:OUTDATES]->(o:Opinion) WHERE substring(e.at_start, 0, 4) < substring(o.decided, 0, 4) RETURN count(*) AS n",
    )["rows"][0]["n"]
    assert bad == 0


def test_every_outdated_decision_is_flagged_stale(conn):
    n = q.run(
        conn,
        "MATCH (:Event)-[:OUTDATES]->(o:Opinion) WHERE NOT EXISTS { MATCH (o)-[r:RESTS_ON {stale: true}]->(:Statute) } RETURN count(DISTINCT o) AS n",
    )["rows"][0]["n"]
    assert n == 0


def test_finance_review_signal_is_real_and_dated(conn):
    rows = q.at_risk(conn, "finance")["needs_review"]["rows"]
    assert rows and all("snapshot" in r["why"] and "latest 20" in r["why"] for r in rows)


def test_as_of_changes_with_date(conn):
    sid = "statute:Tex. Tax Code § 151.051"
    early, late = q.as_of(conn, sid, "2002-01-01"), q.as_of(conn, sid, "2026-11-20")
    assert early["decisions_in_scope"] < late["decisions_in_scope"]
    assert (
        q.as_of(conn, "statute:C.R.S. § 14-10-115", "2026-11-20")["outdated_by_then"]
        >= q.as_of(conn, "statute:C.R.S. § 14-10-115", "2005-01-01")["outdated_by_then"]
    )
    with pytest.raises(q.QueryError):
        q.as_of(conn, sid, "yesterday")


# ---- GEOID and GIS
def test_geoid_parse_and_hierarchy(conn):
    g = q.geoid(conn, "48453")
    assert (
        g["level"] == "county"
        and g["parts"] == {"state": "48", "county": "453"}
        and g["in_graph"]["name"].startswith("Travis")
    )
    assert [a["geoid"] for a in g["ancestors"]["rows"]] == [None, "48"]
    assert q.geoid(conn, "08")["children"]["rows"]
    with pytest.raises(q.QueryError):
        q.geoid(conn, "4845")
    assert q.geoid(conn, "484530001001")["level"] == "block group"


def test_county_geoids_start_with_state_geoid(conn):
    n = q.run(
        conn,
        "MATCH (c:Jurisdiction {level: 'county'})-[:PART_OF]->(s:Jurisdiction) WHERE NOT c.geoid STARTS WITH s.geoid RETURN count(c) AS n",
    )["rows"][0]["n"]
    assert n == 0


def test_nearby_uses_point_distance(conn):
    rows = q.nearby(conn, 30.2672, -97.7431, 60)["rows"]
    assert (
        rows[0]["jurisdiction"].startswith("Travis")
        and all(r["km"] <= 60 for r in rows)
        and [r["km"] for r in rows] == sorted(r["km"] for r in rows)
    )


def test_typed_values_are_typed(conn):
    r = q.run(
        conn,
        "MATCH (e:Event {at: '2013-06-14'}) RETURN e.start_d.year AS y, e.start_d + duration('P1M') AS next LIMIT 1",
    )["rows"]
    assert r and r[0]["y"] == 2013 and str(r[0]["next"]) == "2013-07-14"


# ---- quantified path patterns
def test_qpp_reach_matches_variable_length(conn):
    sid = "statute:Tex. Tax Code § 151.051"
    a = {(r["domain"], r["kind"]): r["nodes"] for r in q.qpp(conn, sid, 4)["rows"]}
    b = q.run(
        conn,
        "MATCH (d)-[:RESTS_ON*1..4]->(t:Statute {id: $i}) RETURN d.domain AS domain, labels(d)[0] AS kind, count(DISTINCT d) AS n",
        {"i": sid},
    )["rows"]
    assert a == {(r["domain"], r["kind"]): r["n"] for r in b}


def test_stale_chains_cover_every_domain_signal(conn):
    doms = {r["domain"] for r in q.stale_chains(conn)["rows"]}
    assert {"law", "health"} <= doms
    with pytest.raises(q.QueryError):
        q.qpp(conn, "statute:Tex. Tax Code § 151.051", 99)


def test_cli_new_commands(conn, tmp_path, capsys):
    from sovctx.cli import main

    db = ROOT / "store" / "sovctx.rl"
    if not db.exists():
        pytest.skip("committed store not present")
    assert main(["--db", str(db), "geoid", "48"]) == 0
    assert json.loads(capsys.readouterr().out)["level"] == "state"
