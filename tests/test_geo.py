"""Geo layer tests: rules on the committed-store fixture, spec interface on a from-scratch store."""

import shutil
import sys
import tempfile
from pathlib import Path

import pytest
import relate

ROOT = Path(__file__).resolve().parents[1]
HOME = ROOT if (ROOT / "src" / "sovctx" / "queries.py").exists() else ROOT.parents[1] / "sovctx"  # applied vs bundle
STORE = HOME / "store" / "sovctx.rl"
sys.path.insert(0, str(HOME / "src"))
import sovctx  # noqa: E402

sovctx.__path__.append(str(ROOT / "src" / "sovctx"))  # no-op once applied
from sovctx import geo  # noqa: E402
from sovctx.queries import QueryError  # noqa: E402

AUSTIN = (30.2672, -97.7431)


@pytest.fixture(scope="module")
def conn(tmp_path_factory):
    p = tmp_path_factory.mktemp("s") / "s.rl"
    shutil.copy(STORE, p)
    c = relate.connect(str(p))
    yield c
    c.close()


def test_points_are_wgs84_and_not_swapped(conn):
    bad = geo.run(
        conn,
        "MATCH (j:Jurisdiction) WHERE j.loc IS NOT NULL AND (j.loc.srid <> 4326 OR j.loc.latitude <> j.lat "
        "OR j.loc.longitude <> j.lon OR j.loc.latitude < 17 OR j.loc.latitude > 72 OR j.loc.longitude > -60) "
        "RETURN count(j) AS n",
    )["rows"][0]["n"]
    assert bad == 0


@pytest.mark.parametrize("lat,lon", [(-97.74, 30.27), (91, 0), (0, 181), ("x", 1)])
def test_swapped_or_bad_coordinates_fail(lat, lon):
    with pytest.raises(QueryError):
        geo.check_latlon(lat, lon)


def test_index_is_idempotent_and_online(conn):
    geo.ensure_point_index(conn)
    geo.ensure_point_index(conn)
    rows = geo.run(conn, "SHOW INDEXES")["rows"]
    mine = [r for r in rows if POINT_NAME in str(r)]
    assert len(mine) == 1 and "POINT" in str(mine[0]).upper()


POINT_NAME = geo.POINT_INDEX


def test_radius_matches_old_nearby_and_is_strict(conn):
    new = geo.within_radius(conn, *AUSTIN, km=60)["rows"]
    old = geo.nearby(conn, *AUSTIN, 60)["rows"]
    assert {r["id"] for r in new} <= {r["id"] for r in old}
    assert new[0]["jurisdiction"].startswith("Travis")
    assert all(r["km"] < 60.1 for r in new)


def test_radius_filter_sits_in_where_for_the_index():
    c = geo.radius_cypher()
    assert "WHERE point.distance(j.loc," in c and "WITH" not in c


def test_nearest_k_is_bounded_and_ordered(conn):
    r = geo.nearest(conn, *AUSTIN, k=3, max_km=120)["rows"]
    assert len(r) == 3 and [x["km"] for x in r] == sorted(x["km"] for x in r)
    with pytest.raises(QueryError):
        geo.nearest(conn, *AUSTIN, k=0)
    with pytest.raises(QueryError):
        geo.within_radius(conn, *AUSTIN, km=1e9)


def test_bbox_contains_austin_not_dallas(conn):
    ids = {r["jurisdiction"] for r in geo.in_bbox(conn, 29.9, -98.2, 30.7, -97.3)["rows"]}
    assert any(n.startswith("Travis") for n in ids) and not any(n.startswith("Dallas") for n in ids)
    with pytest.raises(QueryError):
        geo.in_bbox(conn, 31, -98, 30, -97)


def test_stale_near_returns_only_stale_edges(conn):
    r = geo.stale_near(conn, *AUSTIN, km=150)["rows"]
    assert all(x["jurisdiction"] == "jur:US-TX" for x in r)


def test_dbhits_do_not_grow_with_index(conn):
    params = {"lat": AUSTIN[0], "lon": AUSTIN[1], "m": 60000.0}
    after = geo.dbhits(conn, geo.radius_cypher(), params)
    if after is None:
        pytest.skip("driver exposes no PROFILE plan text; use tools/geo_profile.sh on the CLI")
    assert after < 376  # full scan of the 376 counties reports >= 376 hits


PL = [
    {"name": "Riverside Office", "latitude": 45.5231, "longitude": -122.6765},
    {"name": "Bean There", "latitude": 45.5262, "longitude": -122.6789},
    {"name": "Ferry Cafe", "latitude": 45.5122, "longitude": -122.6587},
    {"name": "Hilltop Roasters", "latitude": 45.5428, "longitude": -122.7011},
    {"name": "Harbor Library", "latitude": 45.5190, "longitude": -122.6730},
    {"name": "Eastside Cafe", "latitude": 45.5155, "longitude": -122.6205},
    {"name": "Pier Cafe", "latitude": 47.6097, "longitude": -122.3331},
    {"name": "North Library", "latitude": 47.6205, "longitude": -122.3493},
]


@pytest.fixture()
def c():
    with tempfile.TemporaryDirectory() as d:
        conn = relate.connect(str(Path(d) / "g.rl"))
        assert geo.load_points(conn, "Place", PL)["loaded"] == 8
        geo.load_points(conn, "Place", [])  # idempotent index
        yield conn
        conn.close()


def test_radius_matches_guide(c):
    r = geo.query(c, {"op": "radius", "label": "Place", "lat": 45.5231, "lon": -122.6765, "km": 2})["rows"]
    assert [x["name"] for x in r] == ["Riverside Office", "Bean There", "Harbor Library", "Ferry Cafe"]
    assert r[0]["meters"] == 0 and 390 <= r[1]["meters"] <= 396


def test_nearest_requires_radius_and_is_ordered(c):
    with pytest.raises(QueryError):
        geo.query(c, {"op": "nearest", "label": "Place", "lat": 45.5, "lon": -122.6, "k": 2})
    r = geo.query(c, {"op": "nearest", "label": "Place", "lat": 45.5231, "lon": -122.6765, "k": 2, "max_km": 25})[
        "rows"
    ]
    assert [x["name"] for x in r] == ["Riverside Office", "Bean There"]


def test_bbox_and_geojson_order(c):
    g = geo.query(
        c,
        {
            "op": "bbox",
            "label": "Place",
            "south": 47.0,
            "west": -123.0,
            "north": 48.0,
            "east": -122.0,
            "format": "geojson",
        },
    )
    assert {f["properties"]["name"] for f in g["features"]} == {"Pier Cafe", "North Library"}
    lon, lat = g["features"][0]["geometry"]["coordinates"]
    assert lon < 0 < lat  # [longitude, latitude]


@pytest.mark.parametrize(
    "spec",
    [
        {"op": "radius", "label": "Place", "lat": -122.6, "lon": 45.5, "km": 1},
        {"op": "nope"},
        {"op": "radius", "label": "Pl ace; DROP", "lat": 1, "lon": 1, "km": 1},
    ],
)
def test_bad_specs_fail_loudly(c, spec):
    with pytest.raises(QueryError):
        geo.query(c, spec)


def test_demo_geo_on_committed_store(tmp_path):
    import shutil

    store = STORE
    shutil.copy(store, tmp_path / "s.rl")
    conn = relate.connect(str(tmp_path / "s.rl"))
    d = geo.demo(conn)
    assert d["nearby"]["rows"][0]["geoid"] == "48453" and d["bbox"]["rows"] and d["stale_near"]["rows"]
    assert set(geo.VERBS) == {"nearby", "bbox", "stale_near"}
    conn.close()


def test_verify_claims_resolves_and_flags(conn):
    ok = geo.verify_claims(conn, "Travis County (GEOID 48453) is about 8.5 km from the point 30.2672, -97.7431.")
    assert ok["problems"] == [] and ok["resolved"] == ok["checked"] >= 2
    bad = geo.verify_claims(
        conn, "GEOID 48999 is Travis County. GEOID 48453 is Denver County, CO. Atlantis County, TX lies there."
    )
    kinds = {p.split(":")[0] for p in bad["problems"]}
    assert {"geoid", "geoid-name", "jurisdiction"} <= kinds


def test_verify_claims_distance_and_swap(conn):
    true_km = geo.within_radius(conn, 30.3352, -97.7824, 400)["rows"]
    d = next(r["km"] for r in true_km if r["geoid"] == "48209")  # Hays from Travis anchor
    good = geo.verify_text(conn, f"Hays County is {d:g} km from Travis County.")
    assert good == []
    wrong = geo.verify_text(conn, "Hays County is 300 km from Travis County.")
    assert wrong and wrong[0].startswith("distance")
    assert geo.verify_text(conn, "Anchor at -97.7431, 130.52") and geo.verify_claims(conn, "")["checked"] == 0


def test_verify_claims_sentence_initial_words(conn):
    assert geo.verify_text(conn, "In Travis County, TX the rule changed. Then Hays County followed.") == []


def test_openapi_spec_matches_verbs_and_tools():
    from sovctx import geospec

    spec = geospec.load(ROOT / "openapi" / "geo.yaml")
    assert set(geospec.operations(spec)) == set(geo.VERBS)
    tools = geospec.mcp_tools(spec)
    assert set(tools) >= set(geo.MCP_TOOLS)
    for name, (_d, props, req) in geo.MCP_TOOLS.items():
        assert set(props) <= set(tools[name][1]) and set(req) == set(tools[name][2]), name
    for op, (_fn, required, optional) in geo.VERBS.items():
        ps = {p["name"] for p in geospec.operations(spec)[op]["parameters"]}
        assert ps == set(required) | set(optional), op


def test_check_args_enforces_spec_bounds():
    from sovctx import geospec

    spec = geospec.load(ROOT / "openapi" / "geo.yaml")
    assert geospec.check_args(spec, "nearby", {"lat": 30.27, "lon": -97.74}) == []
    bad = geospec.check_args(spec, "nearby", {"lat": 130, "km": 0, "level": "city", "x": 1})
    assert len(bad) == 5  # lat above 90, lon required, km exclusive minimum, level enum, unknown x
    nodes, edges = geospec.graph(spec)
    assert {n["id"] for n in nodes if n["label"] == "Operation"} == {
        "op:geo/nearby",
        "op:geo/bbox",
        "op:geo/stale_near",
    }
    assert all(e["prov"] for e in edges)


def test_census_albers_reproduces_existing_px():
    import importlib.util
    import json

    tool = ROOT.parents[1] / "harvest" / "tools" / "geo_census.py"
    if not tool.exists():
        pytest.skip("harvest tool not in this tree")
    spec = importlib.util.spec_from_file_location("geo_census", tool)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    d = json.load(open(HOME / "data" / "geo" / "jurisdictions.json"))
    worst = max(
        abs(mod.albers(c["lat"], c["lon"])[0] - c["px"]) + abs(mod.albers(c["lat"], c["lon"])[1] - c["py"])
        for c in d["counties"]
    )
    assert worst < 1.0
