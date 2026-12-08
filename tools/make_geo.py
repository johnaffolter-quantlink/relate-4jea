"""Build data/geo/jurisdictions.json and explorer/geo/us-states.json from the vendored us-atlas TopoJSON (Census-derived, public domain).

States get GEOID (state FIPS), USPS code, centroid lat/lon and projected map position. Counties for TX, CO and CA get 5-digit GEOID
(state FIPS + county FIPS) and the same fields. Centroids are area-weighted over the largest ring; this is a map anchor, not a legal seat.
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
V = ROOT / "explorer" / "vendor" / "us-atlas"
USPS = dict(
    zip(
        "01 02 04 05 06 08 09 10 11 12 13 15 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30 31 32 33 34 35 36 37 38 39 40 41 42 44 45 46 47 48 49 50 51 53 54 55 56 60 66 69 72 78".split(),
        "AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY AS GU MP PR VI".split(),
    )
)
KEEP_COUNTIES = {"48", "08", "06"}


def decode(topo: dict):
    sc, tr = topo["transform"]["scale"], topo["transform"]["translate"]
    arcs = []
    for a in topo["arcs"]:
        x = y = 0
        pts = []
        for dx, dy in a:
            x += dx
            y += dy
            pts.append((x * sc[0] + tr[0], y * sc[1] + tr[1]))
        arcs.append(pts)

    def ring(idx):
        out = []
        for i in idx:
            pts = arcs[i] if i >= 0 else arcs[~i][::-1]
            out.extend(pts if not out else pts[1:])
        return out

    return ring


def polygons(g, ring):
    if g["type"] == "Polygon":
        return [[ring(r) for r in g["arcs"]]]
    return [[ring(r) for r in p] for p in g["arcs"]]


def centroid(poly_rings):
    best = None
    for rings in poly_rings:
        r = rings[0]
        a = cx = cy = 0.0
        for (x0, y0), (x1, y1) in zip(r, r[1:] + r[:1]):
            c = x0 * y1 - x1 * y0
            a += c
            cx += (x0 + x1) * c
            cy += (y0 + y1) * c
        if a and (best is None or abs(a) > abs(best[0])):
            best = (a, cx / (3 * a), cy / (3 * a))
    if best is None:
        pts = [p for rs in poly_rings for p in rs[0]]
        return sum(x for x, _ in pts) / len(pts), sum(y for _, y in pts) / len(pts)
    return best[1], best[2]


def layer(name: str, geo: str, alb: str):
    tg, ta = json.loads((V / geo).read_text()), json.loads((V / alb).read_text())
    rg, ra = decode(tg), decode(ta)
    out = []
    alb = {x["id"]: x for x in ta["objects"][name]["geometries"]}
    for g in tg["objects"][name]["geometries"]:
        ga = alb.get(g["id"])
        if ga is None or "arcs" not in ga or not ga["arcs"]:
            continue
        lon, lat = centroid(polygons(g, rg))
        px, py = centroid(polygons(ga, ra))
        out.append((g, ga, lon, lat, px, py, polygons(ga, ra)))
    return out


def main():
    states, counties, paths = [], [], {}
    for g, ga, lon, lat, px, py, polys in layer("states", "states-10m.json", "states-albers-10m.json"):
        gid = g["id"]
        states.append(
            {
                "geoid": gid,
                "usps": USPS.get(gid),
                "name": g["properties"]["name"],
                "lat": round(lat, 4),
                "lon": round(lon, 4),
                "px": round(px, 1),
                "py": round(py, 1),
            }
        )
        paths[gid] = "".join("M" + "L".join(f"{x:.1f},{y:.1f}" for x, y in r) + "Z" for p in polys for r in p)
    for g, ga, lon, lat, px, py, polys in layer("counties", "counties-10m.json", "counties-albers-10m.json"):
        if g["id"][:2] in KEEP_COUNTIES:
            counties.append(
                {
                    "geoid": g["id"],
                    "state": g["id"][:2],
                    "name": g["properties"]["name"],
                    "lat": round(lat, 4),
                    "lon": round(lon, 4),
                    "px": round(px, 1),
                    "py": round(py, 1),
                }
            )
    (ROOT / "data" / "geo").mkdir(parents=True, exist_ok=True)
    (ROOT / "data" / "geo" / "jurisdictions.json").write_text(
        json.dumps(
            {
                "source": "us-atlas 3 (US Census Bureau cartographic boundaries, public domain)",
                "states": states,
                "counties": counties,
            },
            separators=(",", ":"),
        )
    )
    (ROOT / "explorer" / "geo").mkdir(parents=True, exist_ok=True)
    (ROOT / "explorer" / "geo" / "us-states.json").write_text(json.dumps(paths, separators=(",", ":")))
    print(len(states), "states", len(counties), "counties")


if __name__ == "__main__":
    main()
