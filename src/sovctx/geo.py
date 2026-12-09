"""Geospatial layer for sovctx, following the Relate geospatial guide (verified 1.6.0): rules, verbs, one spec interface.

Rules enforced here
  R1  loc is point({latitude, longitude}) (WGS-84, srid 4326); lat/lon range-checked so a swap fails loudly.
  R2  one named point index, CREATE POINT INDEX ... IF NOT EXISTS (idempotent).
  R3  radius filter is `point.distance(j.loc, <center>) < $meters` as the ONLY predicate in WHERE (measured on the
      376-county store: 428 -> 5 db hits; adding `AND j.level = ...` or a later WITH...WHERE left 376). Filter level on rows.
  R4  box filter is point.withinBBox(j.loc, <south-west>, <north-east>).
  R5  nearest-k always carries a radius; unbounded ORDER BY distance LIMIT k reads every node of the label.
"""

from __future__ import annotations

import re

from .queries import QueryError, run

POINT_INDEX = "jurisdiction_loc"
POINT_INDEX_STMT = f"CREATE POINT INDEX {POINT_INDEX} IF NOT EXISTS FOR (j:Jurisdiction) ON (j.loc)"
LEVELS = ("county", "state")
MAX_KM = 5000.0

_CENTER = "point({latitude: $lat, longitude: $lon})"


def ensure_point_index(conn) -> None:
    """Idempotent; safe to call on every open."""
    for _ in conn.execute(POINT_INDEX_STMT):
        pass


def check_latlon(lat, lon) -> tuple[float, float]:
    try:
        la, lo = float(lat), float(lon)
    except (TypeError, ValueError):
        raise QueryError(f"lat/lon must be numbers, got {lat!r}, {lon!r}", "pass decimal degrees") from None
    if not -90.0 <= la <= 90.0:
        raise QueryError(
            f"latitude {la} outside [-90, 90]", "latitude first, longitude second; US longitudes are negative"
        )
    if not -180.0 <= lo <= 180.0:
        raise QueryError(f"longitude {lo} outside [-180, 180]", "decimal degrees, west is negative")
    return la, lo


def _level(level):
    if level not in LEVELS:
        raise QueryError(f"unknown level {level!r}", "level is county or state")
    return level


def _km(km):
    k = float(km)
    if not 0 < k <= MAX_KM:
        raise QueryError(f"km {k} out of range", f"radius is a positive number up to {MAX_KM:g} km")
    return k


def radius_cypher() -> str:
    return (
        "MATCH (j:Jurisdiction) "
        f"WHERE point.distance(j.loc, {_CENTER}) < $m "
        "RETURN j.id AS id, j.level AS level, j.text AS jurisdiction, j.geoid AS geoid, "
        f"round(point.distance(j.loc, {_CENTER}) / 100.0) / 10.0 AS km ORDER BY km, id"
    )


def within_radius(conn, lat, lon, km=100.0, level="county", limit=50):
    la, lo = check_latlon(lat, lon)
    _level(level)
    out = run(conn, radius_cypher(), {"lat": la, "lon": lo, "m": _km(km) * 1000.0}, 10**6)
    rows = [r for r in out["rows"] if r["level"] == level]
    return {**out, "rows": rows[:limit], "truncated": len(rows) > limit, "limit": limit}


def nearest(conn, lat, lon, k=5, max_km=250.0, level="county"):
    """Nearest k within max_km. The radius is mandatory by design (R5)."""
    if not 1 <= int(k) <= 100:
        raise QueryError(f"k {k} out of range", "k is 1..100")
    return within_radius(conn, lat, lon, max_km, level, limit=int(k))


def in_bbox(conn, south, west, north, east, level="county", limit=200):
    s, w = check_latlon(south, west)
    n, e = check_latlon(north, east)
    if s >= n:
        raise QueryError(f"south {s} must be below north {n}", "south, west, north, east in that order")
    return run(
        conn,
        "MATCH (j:Jurisdiction {level: $l}) "
        "WHERE point.withinBBox(j.loc, point({latitude: $s, longitude: $w}), point({latitude: $n, longitude: $e})) "
        "RETURN j.id AS id, j.text AS jurisdiction, j.geoid AS geoid ORDER BY id",
        {"l": _level(level), "s": s, "w": w, "n": n, "e": e},
        limit,
    )


def stale_near(conn, lat, lon, km=150.0, limit=50):
    """Which decisions resting on an amended provision belong to the states of counties within km of here.
    Counties are anchor points (centroids): the answer is jurisdiction-level, not parcel-level."""
    la, lo = check_latlon(lat, lon)
    return run(
        conn,
        "MATCH (c:Jurisdiction) "
        f"WHERE point.distance(c.loc, {_CENTER}) < $m "
        "MATCH (c)-[:PART_OF]->(s:Jurisdiction) WHERE c.level = 'county' "
        "WITH s, count(c) AS counties_in_range "
        "MATCH (a)-[:IN_JURISDICTION]->(s) WHERE (a:Opinion OR a:Rule) "
        "MATCH (a)-[r:RESTS_ON {stale: true}]->(b) "
        "RETURN s.id AS jurisdiction, counties_in_range, a.id AS id, labels(a)[0] AS label, "
        "coalesce(a.text, a.id) AS text, b.id AS support, r.stale_reason AS why ORDER BY jurisdiction, id",
        {"lat": la, "lon": lo, "m": _km(km) * 1000.0},
        limit,
    )


def dbhits(conn, cypher, params=None):
    """PROFILE a statement; total actual.db_hits over the plan tree (relate-db 1.6.0 cursor.consume().plan['root']).
    Evidence helper: call before and after ensure_point_index. None if the plan is unavailable."""
    cur = conn.execute("PROFILE " + cypher, params or {})
    for _ in cur:
        pass
    try:
        root = cur.consume().plan["root"]
    except Exception:
        return None

    def walk(n):
        t = (n.get("actual") or {}).get("db_hits") or 0
        return t + sum(walk(c) for c in n.get("children") or [])

    return walk(root)


# ---- one JSON-spec interface, GeoJSON output, from-scratch loader, canonical verbs
_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
OPS = ("radius", "bbox", "nearest", "stale_near")


def _ident(v, what):
    if not isinstance(v, str) or not _IDENT.match(v):
        raise QueryError(f"bad {what} {v!r}", "letters, digits, underscore; not starting with a digit")
    return v


def load_points(conn, label, rows, prop="loc", key="id", lat="latitude", lon="longitude", index=None):
    """From scratch: create nodes with a WGS-84 point and the named point index. rows = list of dicts with key, lat, lon, any extras."""
    label, prop = _ident(label, "label"), _ident(prop, "prop")
    for r in rows:
        check_latlon(r[lat], r[lon])
        extra = {k: v for k, v in r.items() if k not in (lat, lon)}
        conn.execute(
            f"CREATE (n:{label} $p) SET n.{prop} = point({{latitude: $la, longitude: $lo}})",
            {"p": extra, "la": float(r[lat]), "lo": float(r[lon])},
        )
    name = _ident(index or f"{label.lower()}_{prop}", "index")
    for _ in conn.execute(f"CREATE POINT INDEX {name} IF NOT EXISTS FOR (n:{label}) ON (n.{prop})"):
        pass
    return {"loaded": len(rows), "index": name}


def _radius(conn, label, prop, name, lat, lon, meters, limit):
    la, lo = check_latlon(lat, lon)
    cy = (
        f"MATCH (n:{label}) WHERE point.distance(n.{prop}, point({{latitude: $la, longitude: $lo}})) < $m "
        f"RETURN n.{name} AS name, n.{prop}.latitude AS latitude, n.{prop}.longitude AS longitude, "
        f"round(point.distance(n.{prop}, point({{latitude: $la, longitude: $lo}}))) AS meters ORDER BY meters, name"
    )
    return run(conn, cy, {"la": la, "lo": lo, "m": float(meters)}, limit)


def query(conn, spec: dict) -> dict:
    op = spec.get("op")
    if op not in OPS:
        raise QueryError(f"unknown op {op!r}", f"op is one of {', '.join(OPS)}")
    label = _ident(spec.get("label", "Jurisdiction"), "label")
    prop = _ident(spec.get("prop", "loc"), "prop")
    name = _ident(spec.get("name", "text" if label == "Jurisdiction" else "name"), "name")
    limit = int(spec.get("limit", 50))
    if op == "radius":
        out = _radius(conn, label, prop, name, spec["lat"], spec["lon"], _km(spec["km"]) * 1000.0, limit)
    elif op == "nearest":
        if "max_km" not in spec:
            raise QueryError("nearest needs max_km", "an unbounded nearest-k scans every node of the label")
        k = int(spec.get("k", 5))
        if not 1 <= k <= 100:
            raise QueryError(f"k {k} out of range", "k is 1..100")
        out = _radius(conn, label, prop, name, spec["lat"], spec["lon"], _km(spec["max_km"]) * 1000.0, k)
    elif op == "bbox":
        s, w = check_latlon(spec["south"], spec["west"])
        n, e = check_latlon(spec["north"], spec["east"])
        if s >= n:
            raise QueryError(f"south {s} must be below north {n}", "south, west, north, east")
        out = run(
            conn,
            f"MATCH (n:{label}) WHERE point.withinBBox(n.{prop}, point({{latitude: $s, longitude: $w}}), point({{latitude: $n, longitude: $e}})) "
            f"RETURN n.{name} AS name, n.{prop}.latitude AS latitude, n.{prop}.longitude AS longitude ORDER BY name",
            {"s": s, "w": w, "n": n, "e": e},
            limit,
        )
    else:
        out = stale_near(conn, spec["lat"], spec["lon"], spec.get("km", 150.0), limit)
    out = {**out, "op": op}
    if spec.get("format") == "geojson":
        return to_geojson(out)
    return out


def to_geojson(out: dict) -> dict:
    feats = []
    for r in out["rows"]:
        if r.get("latitude") is None:
            continue
        props = {k: v for k, v in r.items() if k not in ("latitude", "longitude")}
        feats.append(
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [r["longitude"], r["latitude"]]},
                "properties": props,
            }
        )
    return {"type": "FeatureCollection", "features": feats, "op": out.get("op")}


# ---- canonical verbs: same names and arguments as the CLI, MCP and chat verbs (nearby, bbox, stale_near)
def nearby(conn, lat, lon, km=100.0, level="county", limit=50):
    """Existing sovctx verb, now index-eligible."""
    return within_radius(conn, lat, lon, km, level, limit)


def bbox(conn, south, west, north, east, level="county", limit=200):
    return in_bbox(conn, south, west, north, east, level, limit)


VERBS = {
    "nearby": (nearby, ["lat", "lon"], ["km", "level", "limit"]),
    "bbox": (bbox, ["south", "west", "north", "east"], ["level", "limit"]),
    "stale_near": (stale_near, ["lat", "lon"], ["km", "limit"]),
}
MCP_TOOLS = {  # (description, properties, required): paste into mcp_server TOOLS as sovctx_<verb>
    "sovctx_bbox": (
        "Counties or states whose anchor point lies in a lat/lon box (Relate point.withinBBox).",
        {k: {"type": "number"} for k in ("south", "west", "north", "east")} | {"level": {"type": "string"}},
        ["south", "west", "north", "east"],
    ),
    "sovctx_stale_near": (
        "Decisions and rules near a point that rest on later-amended law, via counties within km (point.distance).",
        {"lat": {"type": "number"}, "lon": {"type": "number"}, "km": {"type": "number"}},
        ["lat", "lon"],
    ),
}


def demo(conn):
    """`sovctx demo geo`: Austin, three verbs, one story. Returns plain data so CLI, chat and page render it the same way."""
    a = (30.2672, -97.7431)
    return {
        "story": "What law changed near Austin, and which decisions there rest on it?",
        "nearby": nearby(conn, *a, 60, "county", 5),
        "bbox": bbox(conn, 29.9, -98.2, 30.7, -97.3, "county", 5),
        "stale_near": stale_near(conn, *a, 150, 5),
    }


# ---- grounding: every location claim in prose must resolve to a Jurisdiction node (called by the harness verifier)
_GEOID = re.compile(r"GEOID\s*[:=]?\s*(\d{2}|\d{5})\b", re.I)
_COUNTY = re.compile(
    r"\b([A-Z][A-Za-z.'\-]+(?: [A-Z][A-Za-z.'\-]+)*) County(?:,? (TX|CO|CA|Texas|Colorado|California))?"
)
_COORD = re.compile(r"(?<![\d.])(-?\d{1,3}\.\d{2,})\s*,\s*(-?\d{1,3}\.\d{2,})(?![\d.])")
_DIST = re.compile(
    r"([A-Z][A-Za-z.'\-]+(?: [A-Z][A-Za-z.'\-]+)*) County[^.\n]{0,60}?(\d+(?:\.\d+)?)\s*km[^.\n]{0,30}?"
    r"([A-Z][A-Za-z.'\-]+(?: [A-Z][A-Za-z.'\-]+)*) County"
)
_STATE = {"Texas": "TX", "Colorado": "CO", "California": "CA"}


def _by_county(conn):
    rows = run(
        conn,
        "MATCH (j:Jurisdiction {level: 'county'}) RETURN j.id AS id, j.name AS name, j.text AS text, j.geoid AS geoid, j.lat AS lat, j.lon AS lon",
        limit=10**6,
    )["rows"]
    out = {}
    for r in rows:
        out.setdefault(r["name"], []).append(r)
    return out, {r["geoid"]: r for r in rows}


def _meters(conn, a, b):
    r = run(
        conn,
        "MATCH (x:Jurisdiction {id: $a}), (y:Jurisdiction {id: $b}) RETURN point.distance(x.loc, y.loc) AS m",
        {"a": a["id"], "b": b["id"]},
    )["rows"]
    return r[0]["m"] if r else None


def _key(by_name, name):
    """Sentence-initial words attach to the match ("In Travis"): drop leading words until a known county name."""
    w = name.split()
    return next((k for k in (" ".join(w[i:]) for i in range(len(w))) if k in by_name), None)


def _county(by_name, name, st):
    c = by_name.get(_key(by_name, name) or name, [])
    if st:
        usps = _STATE.get(st, st)
        c = [x for x in c if x["text"].endswith(f", {usps}")]
    return c[0] if len(c) == 1 else None


def verify_claims(conn, text: str) -> dict:
    """Deterministic check of location claims in prose. Returns problems (strings, like intent.verify_text), plus
    checked/resolved counts the harness uses for its grounding score. A problem means "re-check", not "wrong".
    Checks: GEOID resolves; GEOID matches the county named next to it; coordinates in range and, when they match no anchor,
    reported as unanchored; stated km between two counties recomputed with point.distance (tolerance max(2 km, 5%))."""
    t = text or ""
    by_name, by_geoid = _by_county(conn)
    states = {
        r["geoid"]
        for r in run(conn, "MATCH (j:Jurisdiction {level: 'state'}) RETURN j.geoid AS geoid", limit=100)["rows"]
    }
    problems, claims = [], []

    def claim(kind, ok, what):
        claims.append({"kind": kind, "ok": ok, "claim": what})
        if not ok:
            problems.append(f"{kind}: {what}")

    for m in _GEOID.finditer(t):
        g = m.group(1)
        known = g in by_geoid or g in states
        claim("geoid", known, f"GEOID {g} " + ("resolves" if known else "matches no Jurisdiction node"))
        if known and g in by_geoid:
            after = _COUNTY.search(t[m.end() : m.end() + 40])
            cm = after or next(iter(list(_COUNTY.finditer(t[max(0, m.start() - 40) : m.start()]))[-1:]), None)
            if cm:
                named = _county(by_name, cm.group(1), cm.group(2))
                if named:
                    claim(
                        "geoid-name",
                        named["geoid"] == g,
                        f"GEOID {g} is {by_geoid[g]['text']}, text says {cm.group(0)}",
                    )
    for m in _COORD.finditer(t):
        la, lo = float(m.group(1)), float(m.group(2))
        if not (-90 <= la <= 90 and -180 <= lo <= 180):
            claim("coordinates", False, f"{la}, {lo} is outside latitude/longitude range (swapped?)")
            continue
        anchored = any(abs(c["lat"] - la) < 0.01 and abs(c["lon"] - lo) < 0.01 for c in by_geoid.values())
        claims.append({"kind": "coordinates", "ok": True, "claim": f"{la}, {lo}", "anchored": anchored})
    for m in _DIST.finditer(t):
        a, km, b = _county(by_name, m.group(1), None), float(m.group(2)), _county(by_name, m.group(3), None)
        if a and b:
            true_km = (_meters(conn, a, b) or 0) / 1000.0
            ok = abs(true_km - km) <= max(2.0, 0.05 * true_km)
            claim("distance", ok, f"{a['text']} to {b['text']}: stated {km:g} km, graph says {true_km:.1f} km")
    for m in _COUNTY.finditer(t):
        name = m.group(1)
        if _key(by_name, name):
            continue
        claim(
            "jurisdiction", False, f"{m.group(0)} is not a Jurisdiction node in this graph (covers TX, CO, CA counties)"
        )
    ok_n = sum(1 for c in claims if c["ok"])
    return {"problems": problems, "checked": len(claims), "resolved": ok_n, "claims": claims}


def verify_text(conn, text: str) -> list[str]:
    """Harness entry point, same shape as sovharness.intent.verify_text: a list of things to re-check."""
    return verify_claims(conn, text)["problems"]
