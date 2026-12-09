"""Cypher used by the Map tab's reach card (patch11), run on a work copy of the committed store."""

import shutil
from pathlib import Path

import pytest
import relate

_R = Path(__file__).resolve().parents[1]
STORE = (_R if (_R / "store").exists() else _R.parents[1] / "sovctx") / "store" / "sovctx.rl"


@pytest.fixture(scope="module")
def conn(tmp_path_factory):
    p = tmp_path_factory.mktemp("s") / "s.rl"
    shutil.copy(STORE, p)
    c = relate.connect(str(p))
    yield c
    c.close()


def Q(c, cy, p=None):
    return [r.data() for r in c.execute(cy, p or {})]


RADIUS = (
    "MATCH (j:Jurisdiction) WHERE point.distance(j.loc, point({latitude: $a, longitude: $o})) < $m "
    "RETURN j.id AS id, j.level AS level, round(point.distance(j.loc, point({latitude: $a, longitude: $o})) / 100.0) / 10.0 AS km ORDER BY km"
)


def test_radius_near_austin_is_sorted_and_county_level_filterable(conn):
    rows = Q(conn, RADIUS, {"a": 30.2672, "o": -97.7431, "m": 150000.0})
    assert rows[0]["id"] == "geo:48453" and rows[0]["km"] < 10
    assert [r["km"] for r in rows] == sorted(r["km"] for r in rows)
    assert all(r["km"] < 150.05 for r in rows)
    assert {r["level"] for r in rows} <= {"county", "state"}


def test_amendments_per_year_and_reach(conn):
    yrs = Q(
        conn,
        "MATCH (e:Event)-[:AMENDS]->(:Statute)-[:IN_JURISDICTION]->(j:Jurisdiction) WHERE j.id IN $js "
        "RETURN e.start_d.year AS y, count(e) AS n ORDER BY y",
        {"js": ["jur:US-TX"]},
    )
    assert yrs and sum(r["n"] for r in yrs) == 292 and [r["y"] for r in yrs] == sorted(r["y"] for r in yrs)
    reach = Q(
        conn,
        "MATCH (o:Opinion)-[:IN_JURISDICTION]->(j:Jurisdiction) WHERE j.id IN $js OPTIONAL MATCH (o)-[x:RESTS_ON {stale: true}]->(:Statute) "
        "WITH j, o, count(x) AS k RETURN j.id AS id, count(o) AS decisions, sum(CASE WHEN k > 0 THEN 1 ELSE 0 END) AS flagged",
        {"js": ["jur:US-TX"]},
    )
    assert reach[0]["decisions"] >= reach[0]["flagged"] > 0
