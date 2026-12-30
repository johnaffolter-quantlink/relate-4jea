"""Synthetic plasma-cell disorder cohort: four invented people, each a different course.

  m1  low-risk IgG-kappa MGUS, stable over three years
  m2  high-risk IgA-lambda smoldering myeloma that progresses; anemia appears, is held back until a reviewer
      attributes it, then lytic lesions confirm myeloma
  m3  standard-risk IgG-kappa myeloma: D-VRd, transplant, lenalidomide maintenance, MRD-negative
  m4  high-risk IgA-kappa myeloma (del(17p), t(4;14), 1q gain): partial response, progression, second line

Every value is made up. Report text is generated from the values. Nothing here describes a real person.
"""

from __future__ import annotations

import itertools
import random
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
PACK = yaml.safe_load((ROOT / "localguide/packs/myeloma.yaml").read_text())
M = {m["id"]: m for m in PACK["measures"]}


def months(a: str, b: str) -> list[str]:
    y, m = map(int, a.split("-"))
    out = []
    while f"{y:04d}-{m:02d}" <= b:
        out.append(f"{y:04d}-{m:02d}-15")
        m += 1
        if m == 13:
            y, m = y + 1, 1
    return out


def step(points: list[tuple[str, float]]):
    """Value at date d: linear between dated points, flat outside."""

    def f(d: str) -> float:
        if d <= points[0][0]:
            return points[0][1]
        for (d0, v0), (d1, v1) in itertools.pairwise(points):
            if d0 <= d <= d1:
                a = _days(d0, d)
                b = _days(d0, d1) or 1
                return v0 + (v1 - v0) * a / b
        return points[-1][1]

    return f


def _days(a: str, b: str) -> int:
    from datetime import date

    return (date.fromisoformat(b) - date.fromisoformat(a)).days


def _people() -> list[dict]:
    return [
        {
            "id": "m1",
            "name": "M. Okafor",
            "age": 63,
            "sex": "F",
            "course": "Low-risk MGUS, stable",
            "labs": months("2024-01", "2026-10")[::4],
            "series": {
                "mspike": step([("2024-01-15", 0.6), ("2026-10-15", 0.7)]),
                "ife": lambda d: 1,
                "igg_isotype": lambda d: 1,
                "flc_involved": lambda d: 21,
                "flc_ratio": lambda d: 1.4,
                "flc_kl": lambda d: 1.4,
                "calcium": lambda d: 9.4,
                "creatinine": lambda d: 0.8,
                "crcl": lambda d: 88,
                "hgb": lambda d: 13.6,
                "albumin": lambda d: 4.2,
                "b2m": lambda d: 1.9,
            },
            "once": {"2024-02-15": {"bmpc": 4, "plasmacytoma": 0, "lytic_lesions": 0, "mri_focal": 0}},
            "events": [],
            "noise": 0.03,
        },
        {
            "id": "m2",
            "name": "R. Lindqvist",
            "age": 58,
            "sex": "M",
            "course": "High-risk smoldering, progresses",
            "labs": months("2024-01", "2026-10")[::3],
            "series": {
                "mspike": step([("2024-01-15", 2.4), ("2025-07-15", 3.0), ("2026-07-15", 3.7)]),
                "ife": lambda d: 1,
                "igg_isotype": lambda d: 0,
                "flc_involved": step([("2024-01-15", 180), ("2026-07-15", 420)]),
                "flc_ratio": step([("2024-01-15", 28), ("2026-07-15", 64)]),
                "flc_kl": step([("2024-01-15", 0.04), ("2026-07-15", 0.016)]),
                "calcium": lambda d: 9.6,
                "creatinine": lambda d: 1.0,
                "crcl": lambda d: 82,
                "hgb": step([("2024-01-15", 13.1), ("2025-10-15", 12.0), ("2026-04-15", 9.3), ("2026-10-15", 9.0)]),
                "albumin": lambda d: 3.9,
                "b2m": step([("2024-01-15", 2.6), ("2026-10-15", 3.9)]),
            },
            "once": {
                "2024-02-15": {"bmpc": 25, "plasmacytoma": 0, "lytic_lesions": 0, "mri_focal": 1},
                "2026-05-15": {"anemia_attr": 0},
                "2026-07-01": {"anemia_attr": 1, "bmpc": 42, "lytic_lesions": 2, "mri_focal": 3},
            },
            "notes": {
                "2026-05-15": "Hemoglobin fell below 10 g/dL. Attribution pending: CBC timeline, iron studies, B12 "
                "and folate ordered; marrow repeat planned.",
                "2026-07-01": "Iron, B12 and folate normal; no bleeding; marrow plasma cells 42%. Anemia attributed "
                "to the plasma-cell disorder.",
            },
            "events": [],
            "noise": 0.03,
        },
        {
            "id": "m3",
            "name": "A. Moreau",
            "age": 61,
            "sex": "M",
            "course": "Standard-risk myeloma, MRD-negative",
            "labs": months("2024-01", "2026-10"),
            "series": {
                "mspike": step(
                    [
                        ("2024-02-15", 3.8),
                        ("2024-04-15", 2.7),
                        ("2024-05-15", 1.7),
                        ("2024-06-15", 0.9),
                        ("2024-07-15", 0.35),
                        ("2024-09-15", 0.12),
                        ("2024-11-15", 0.0),
                    ]
                ),
                "ife": step([("2024-11-15", 1), ("2024-12-15", 0)]),
                "igg_isotype": lambda d: 1,
                "flc_involved": step([("2024-02-15", 240), ("2024-11-15", 14)]),
                "flc_ratio": step([("2024-02-15", 22), ("2024-11-15", 1.2)]),
                "flc_kl": step([("2024-02-15", 22), ("2024-11-15", 1.2)]),
                "calcium": step([("2024-02-15", 10.2), ("2024-05-15", 9.3)]),
                "creatinine": lambda d: 1.0,
                "crcl": lambda d: 78,
                "hgb": step([("2024-02-15", 10.8), ("2024-08-15", 12.9)]),
                "albumin": lambda d: 3.8,
                "b2m": step([("2024-02-15", 3.1), ("2024-09-15", 2.2)]),
            },
            "ranged": {"ldh": step([("2024-02-15", 190), ("2024-09-15", 170)])},
            "once": {
                "2024-02-01": {
                    "bmpc": 34,
                    "plasmacytoma": 0,
                    "lytic_lesions": 3,
                    "mri_focal": 4,
                    "del17p_ccf": 0,
                    "tp53_mut": 0,
                    "t_4_14": 0,
                    "t_14_16": 0,
                    "t_14_20": 0,
                    "gain_1q": 2,
                    "del_1p32": 0,
                    "mrd": 0,
                },
                "2025-01-10": {"bmpc": 2, "mrd": 2},
                "2025-07-10": {"bmpc": 1, "mrd": 3},
            },
            "events": [
                {"date": "2024-03-01", "factor": "d_vrd", "line": 1, "title": "Line 1: D-VRd induction"},
                {"date": "2024-08-20", "factor": "asct", "line": 1, "title": "Melphalan 200 and autologous transplant"},
                {"date": "2024-11-01", "factor": "len_maint", "line": 1, "title": "Lenalidomide maintenance"},
            ],
            "noise": 0.0,
        },
        {
            "id": "m4",
            "name": "J. Banerjee",
            "age": 67,
            "sex": "F",
            "course": "High-risk myeloma, relapse",
            "labs": months("2024-01", "2026-10"),
            "series": {
                "mspike": step(
                    [
                        ("2024-01-15", 4.2),
                        ("2024-03-15", 2.6),
                        ("2024-06-15", 1.1),
                        ("2024-10-15", 0.6),
                        ("2025-01-15", 0.7),
                        ("2025-04-15", 1.4),
                        ("2025-06-15", 1.6),
                        ("2025-09-15", 0.5),
                        ("2026-01-15", 0.15),
                        ("2026-10-15", 0.1),
                    ]
                ),
                "ife": lambda d: 1,
                "igg_isotype": lambda d: 0,
                "flc_involved": step(
                    [("2024-01-15", 610), ("2024-10-15", 90), ("2025-04-15", 260), ("2026-01-15", 40)]
                ),
                "flc_ratio": step([("2024-01-15", 85), ("2024-10-15", 9), ("2025-04-15", 30), ("2026-01-15", 3)]),
                "flc_kl": step([("2024-01-15", 85), ("2024-10-15", 9), ("2025-04-15", 30), ("2026-01-15", 3)]),
                "calcium": step([("2024-01-15", 11.6), ("2024-03-15", 9.5)]),
                "creatinine": step([("2024-01-15", 1.0), ("2026-10-15", 1.1)]),
                "crcl": lambda d: 52,
                "hgb": step([("2024-01-15", 9.2), ("2024-06-15", 11.6), ("2025-04-15", 10.4), ("2026-01-15", 11.9)]),
                "albumin": step([("2024-01-15", 3.1), ("2024-10-15", 3.7)]),
                "b2m": step([("2024-01-15", 6.1), ("2024-10-15", 3.0), ("2025-04-15", 4.4), ("2026-01-15", 2.8)]),
            },
            "ranged": {
                "ldh": step([("2024-01-15", 310), ("2024-06-15", 200), ("2025-04-15", 260), ("2026-01-15", 190)])
            },
            "once": {
                "2024-01-05": {
                    "anemia_attr": 1,
                    "bmpc": 58,
                    "plasmacytoma": 0,
                    "lytic_lesions": 6,
                    "mri_focal": 9,
                    "del17p_ccf": 45,
                    "tp53_mut": 0,
                    "t_4_14": 1,
                    "t_14_16": 0,
                    "t_14_20": 0,
                    "gain_1q": 3,
                    "del_1p32": 0,
                    "mrd": 0,
                },
                "2024-10-20": {"bmpc": 6, "mrd": 1},
                "2025-04-25": {"bmpc": 22, "lytic_lesions": 7},
            },
            "events": [
                {
                    "date": "2024-01-20",
                    "factor": "d_vrd",
                    "line": 1,
                    "title": "Line 1: D-VRd induction (transplant deferred)",
                },
                {
                    "date": "2025-05-10",
                    "factor": "bispecific_trial",
                    "line": 2,
                    "title": "Line 2: bispecific antibody (trial)",
                },
            ],
            "noise": 0.0,
        },
    ]


def _fmt(m: str, v: float) -> float:
    if m in (
        "ife",
        "igg_isotype",
        "plasmacytoma",
        "lytic_lesions",
        "mri_focal",
        "tp53_mut",
        "t_4_14",
        "t_14_16",
        "t_14_20",
        "gain_1q",
        "del_1p32",
        "mrd",
        "anemia_attr",
    ):
        return round(v)
    if m in ("mspike", "flc_kl", "creatinine", "b2m", "albumin", "calcium", "hgb"):
        return round(v, 2)
    return round(v, 1)


def generate(seed: int = 11) -> dict:
    rnd = random.Random(seed)
    out = []
    for p in _people():
        obs, reports, acc = [], [], 1000
        by_date: dict[str, dict] = {}
        for d in p["labs"]:
            for m, f in p["series"].items():
                v = f(d)
                if p["noise"] and m in ("mspike", "flc_involved", "hgb", "b2m"):
                    v *= 1 + rnd.uniform(-p["noise"], p["noise"])
                by_date.setdefault(d, {})[m] = (_fmt(m, max(v, 0)), None)
            for m, f in p.get("ranged", {}).items():
                by_date[d][m] = (_fmt(m, f(d)), (M[m]["lo"], M[m]["hi"]))
        for d, vals in p["once"].items():
            for m, v in vals.items():
                by_date.setdefault(d, {})[m] = (v, None)
        for d in sorted(by_date):
            groups: dict[str, list] = {}
            for m, (v, rng) in sorted(by_date[d].items()):
                oid = f"{p['id']}-{d}-{m}"
                o = {"id": oid, "measure": m, "value": v, "date": d}
                if rng:
                    o["lo"], o["hi"] = rng
                elif "lo" in M[m]:
                    o["lo"], o["hi"] = M[m]["lo"], M[m]["hi"]
                obs.append(o)
                groups.setdefault(M[m]["report"], []).append(o)
            for kind, rows in groups.items():
                acc += 1
                lines = []
                for o in rows:
                    flag = ""
                    if o.get("hi") is not None and o["value"] > o["hi"]:
                        flag = " H"
                    elif o.get("lo") is not None and o["value"] < o["lo"]:
                        flag = " L"
                    unit = M[o["measure"]]["unit"]
                    lines.append(f"{M[o['measure']]['label']}: {o['value']}{(' ' + unit) if unit else ''}{flag}")
                note = p.get("notes", {}).get(d, "")
                reports.append(
                    {
                        "id": f"{p['id']}-r{acc}",
                        "date": d,
                        "kind": kind,
                        "title": PACK["reports"][kind],
                        "accession": f"SYN-{p['id'].upper()}-{acc}",
                        "lines": lines,
                        "observations": [o["id"] for o in rows],
                        "note": note,
                    }
                )
        events = [dict(e, id=f"{p['id']}-e{i}", kind="start") for i, e in enumerate(p["events"])]
        out.append(
            {
                "id": p["id"],
                "name": p["name"],
                "age": p["age"],
                "sex": p["sex"],
                "course": p["course"],
                "observations": obs,
                "events": events,
                "reports": reports,
                "shared": [],
                "cpms": [],
                "domain": "myeloma",
                "dates": sorted({o["date"] for o in obs} | {"2026-10-31"}),
            }
        )
    return {"synthetic": True, "patients": out}


if __name__ == "__main__":
    c = generate()
    for p in c["patients"]:
        print(p["id"], len(p["observations"]), "observations", len(p["reports"]), "reports")
