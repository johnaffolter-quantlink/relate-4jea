"""Start from nothing: empty store -> points -> index -> every geo use case -> DbHits before/after.
Run: python3 -I examples/geo_from_scratch.py   (needs relate-db; sovctx src and patch9 geo.py on the path)"""

import json
import sys
import tempfile
from pathlib import Path

import relate

ROOT = Path(__file__).resolve().parents[1]
HOME = ROOT if (ROOT / "src" / "sovctx" / "queries.py").exists() else ROOT.parents[1] / "sovctx"
sys.path.insert(0, str(HOME / "src"))
import sovctx  # noqa: E402

sovctx.__path__.append(str(ROOT / "src" / "sovctx"))
from sovctx import geo  # noqa: E402

PLACES = [  # the Relate geospatial guide's eight places
    ("Riverside Office", 45.5231, -122.6765),
    ("Bean There", 45.5262, -122.6789),
    ("Ferry Cafe", 45.5122, -122.6587),
    ("Hilltop Roasters", 45.5428, -122.7011),
    ("Harbor Library", 45.5190, -122.6730),
    ("Eastside Cafe", 45.5155, -122.6205),
    ("Pier Cafe", 47.6097, -122.3331),
    ("North Library", 47.6205, -122.3493),
]


def hits(c, spec):
    return geo.dbhits(c, geoapi_cypher(spec), {"la": spec["lat"], "lo": spec["lon"], "m": spec["km"] * 1000.0})


def geoapi_cypher(spec):
    return (
        "MATCH (n:Place) WHERE point.distance(n.loc, point({latitude: $la, longitude: $lo})) < $m RETURN n.name AS name"
    )


with tempfile.TemporaryDirectory() as d:
    c = relate.connect(str(Path(d) / "geo.rl"))
    # 1. load WITHOUT the index first so the before number is honest
    for name, la, lo in PLACES:
        geo.load_points(c, "Place", [{"name": name, "latitude": la, "longitude": lo}], index="place_loc")
    for _ in c.execute("DROP INDEX place_loc IF EXISTS"):
        pass
    spec = {"op": "radius", "label": "Place", "lat": 45.5231, "lon": -122.6765, "km": 2}
    before = hits(c, spec)
    for _ in c.execute("CREATE POINT INDEX place_loc IF NOT EXISTS FOR (n:Place) ON (n.loc)"):
        pass
    after = hits(c, spec)
    print("radius 2 km:", [(r["name"], r["meters"]) for r in geo.query(c, spec)["rows"]])
    print(
        "nearest 2 within 25 km:",
        [r["name"] for r in geo.query(c, {**spec, "op": "nearest", "k": 2, "max_km": 25})["rows"]],
    )
    print(
        "bbox downtown:",
        [
            r["name"]
            for r in geo.query(
                c, {"op": "bbox", "label": "Place", "south": 45.51, "west": -122.69, "north": 45.53, "east": -122.66}
            )["rows"]
        ],
    )
    print("geojson features:", len(geo.query(c, {**spec, "format": "geojson"})["features"]))
    print(json.dumps({"db_hits_before_index": before, "db_hits_after_index": after}))
    c.close()
