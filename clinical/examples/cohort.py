"""Synthetic patients for the demo. Not real people; values are generated to exercise the rules.

Each patient has quarterly lab reports (2023 to 2026, as text in the same line format the ingester
parses), monthly home blood pressure, medication start events, and active conditions.
"""

from __future__ import annotations

import random

RANGES = {
    "hba1c": (4.0, 5.6, "%", "HbA1c"),
    "glucose_fasting": (70, 99, "mg/dL", "Fasting glucose"),
    "egfr": (60, 120, "mL/min/1.73m2", "eGFR"),
    "creatinine": (0.6, 1.2, "mg/dL", "Creatinine"),
    "uacr": (0, 29, "mg/g", "UACR"),
    "potassium": (3.5, 5.0, "mmol/L", "Potassium"),
    "ldl": (0, 99, "mg/dL", "LDL"),
    "tsh": (0.4, 4.0, "mIU/L", "TSH"),
}
DECIMALS = {"hba1c": 1, "glucose_fasting": 0, "egfr": 0, "creatinine": 2, "uacr": 0, "potassium": 1, "ldl": 0, "tsh": 1}
LAB_DATES = [f"{y}-{m:02d}-{d:02d}" for y in (2023, 2024, 2025, 2026) for m, d in ((1, 12), (4, 10), (7, 11), (10, 9))]


def lerp(a, b, t):
    return a + (b - a) * t


def _patients():
    return [
        {
            "id": "p1",
            "name": "Avery Lindqvist",
            "age": 61,
            "concerns": ["t2d", "ckd", "htn"],
            "events": [
                ("2023-02-01", "metformin", "Started metformin"),
                ("2024-01-20", "statin", "Started a statin"),
                ("2024-06-15", "ace_arb", "Started lisinopril (ACE inhibitor)"),
                ("2025-03-10", "sglt2i", "Started an SGLT2 inhibitor"),
            ],
            "curves": {
                "egfr": lambda t, d: lerp(66, 47, t) + (2 if d >= "2025-03-10" else 0),
                "uacr": lambda t, d: (
                    lerp(22, 150, min(1, t / 0.35))
                    if d < "2024-06-15"
                    else lerp(150, 120, (t - 0.35) / 0.2)
                    if d < "2025-03-10"
                    else lerp(110, 68, (t - 0.55) / 0.45)
                ),
                "hba1c": lambda t, d: (
                    lerp(8.4, 7.6, t / 0.5) if d < "2025-03-10" else lerp(7.4, 6.8, (t - 0.55) / 0.45)
                ),
                "glucose_fasting": lambda t, d: lerp(178, 128, t),
                "potassium": lambda t, d: (
                    (4.6 if d < "2024-06-15" else 5.1 + 0.25 * ((t * 7) % 1)) + (0.25 if d == "2025-10-09" else 0)
                ),
                "creatinine": lambda t, d: lerp(1.12, 1.48, t),
                "ldl": lambda t, d: 128 if d < "2024-01-20" else 86,
                "tsh": lambda t, d: 2.2,
            },
            "bp": (148, 134, 127, "2024-06-15"),
        },
        {
            "id": "p2",
            "name": "Blake Okafor",
            "age": 47,
            "concerns": ["t2d"],
            "events": [("2023-03-05", "metformin", "Started metformin")],
            "curves": {
                "egfr": lambda t, d: 94 + 2 * ((t * 5) % 1),
                "uacr": lambda t, d: 9 + 5 * ((t * 3) % 1),
                "hba1c": lambda t, d: lerp(7.6, 6.5, min(1, t / 0.4)),
                "glucose_fasting": lambda t, d: lerp(150, 104, min(1, t / 0.4)),
                "potassium": lambda t, d: 4.2,
                "creatinine": lambda t, d: 0.82,
                "ldl": lambda t, d: 94,
                "tsh": lambda t, d: 1.6,
            },
            "bp": (126, 124, 122, "2099-01-01"),
        },
        {
            "id": "p3",
            "name": "Casey Moreau",
            "age": 72,
            "concerns": ["ckd", "htn"],
            "events": [
                ("2023-05-02", "ace_arb", "Started losartan (ARB)"),
                ("2025-08-01", "nsaid", "Started ibuprofen for knee pain"),
            ],
            "curves": {
                "egfr": lambda t, d: lerp(38, 29, t / 0.7) if d < "2025-08-01" else lerp(28, 22, (t - 0.7) / 0.3),
                "uacr": lambda t, d: lerp(420, 720, t),
                "hba1c": lambda t, d: 5.6,
                "glucose_fasting": lambda t, d: 96,
                "potassium": lambda t, d: lerp(5.0, 5.7, t) + (0.4 if d == LAB_DATES[-1] else 0),
                "creatinine": lambda t, d: lerp(1.7, 2.6, t),
                "ldl": lambda t, d: 104,
                "tsh": lambda t, d: 3.1,
            },
            "bp": (152, 141, 138, "2023-05-02"),
        },
        {
            "id": "p4",
            "name": "Devon Haas",
            "age": 55,
            "concerns": ["htn", "hld"],
            "events": [
                ("2024-05-14", "statin", "Started a statin"),
                ("2023-09-01", "ace_arb", "Started lisinopril (ACE inhibitor)"),
            ],
            "curves": {
                "egfr": lambda t, d: 80 - 3 * t,
                "uacr": lambda t, d: 12 + 10 * t,
                "hba1c": lambda t, d: 5.5,
                "glucose_fasting": lambda t, d: 92,
                "potassium": lambda t, d: 4.4 + 0.2 * t,
                "creatinine": lambda t, d: 0.98,
                "ldl": lambda t, d: 162 if d < "2024-05-14" else lerp(118, 94, min(1, (t - 0.45) / 0.3)),
                "tsh": lambda t, d: 2.0,
            },
            "bp": (146, 131, 124, "2023-09-01"),
        },
    ]


def generate(seed: int = 7) -> dict:
    rnd = random.Random(seed)
    out = []
    for p in _patients():
        obs, docs, n = [], [], 0
        for i, d in enumerate(LAB_DATES):
            t = i / (len(LAB_DATES) - 1)
            lines = []
            for m, f in p["curves"].items():
                lo, hi, unit, alias = RANGES[m]
                noise = {
                    "egfr": 1.2,
                    "uacr": 4,
                    "hba1c": 0.08,
                    "glucose_fasting": 4,
                    "potassium": 0.05,
                    "creatinine": 0.02,
                    "ldl": 3,
                    "tsh": 0.1,
                }[m]
                v = round(max(0.0, f(t, d) + rnd.uniform(-noise, noise)), DECIMALS[m])
                v = int(v) if DECIMALS[m] == 0 else v
                n += 1
                line = f"{alias} {v} {unit} ({lo:g}-{hi:g})"
                obs.append(
                    {
                        "id": f"{p['id']}-{n}",
                        "measure": m,
                        "value": v,
                        "unit": unit,
                        "date": d,
                        "lo": lo,
                        "hi": hi,
                        "doc": f"{p['id']}-lab-{d}",
                        "line": line,
                    }
                )
                lines.append(line)
            docs.append(
                {
                    "id": f"{p['id']}-lab-{d}",
                    "title": f"Laboratory report {d}",
                    "date": d,
                    "kind": "lab report",
                    "text": f"Riverside Clinic (synthetic) - Laboratory Report\nPatient: {p['name']} (synthetic)\n"
                    f"Collected {d}\n\n" + "\n".join(lines) + "\n",
                }
            )
        start, after, late, change = p["bp"]
        bp_lines = {}
        for y in (2024, 2025, 2026):
            for mo in range(1, 13):
                d = f"{y}-{mo:02d}-20"
                if d > "2026-10-31":
                    continue
                k = (y - 2024) * 12 + mo - 1
                base = start if d < change else (after if d < "2025-06-01" else late)
                sbp = int(round(base + rnd.uniform(-4, 4)))
                dbp = int(round(base * 0.6 + rnd.uniform(-3, 3)))
                for m, v in (("sbp", sbp), ("dbp", dbp)):
                    n += 1
                    obs.append(
                        {
                            "id": f"{p['id']}-{n}",
                            "measure": m,
                            "value": v,
                            "unit": "mmHg",
                            "date": d,
                            "lo": None,
                            "hi": None,
                            "doc": f"{p['id']}-bp-{y}",
                            "line": f"{d},{m},{v}",
                        }
                    )
                bp_lines.setdefault(y, []).append(f"{d},{sbp},{dbp}")
                _ = k
        for y, ls in bp_lines.items():
            docs.append(
                {
                    "id": f"{p['id']}-bp-{y}",
                    "title": f"Home blood pressure log {y}",
                    "date": ls[-1][:10],
                    "kind": "home readings",
                    "text": "date,systolic,diastolic\n" + "\n".join(ls) + "\n",
                }
            )
        events = [
            {"id": f"{p['id']}-e{i + 1}", "date": d, "factor": f, "title": t, "kind": "start"}
            for i, (d, f, t) in enumerate(sorted(p["events"]))
        ]
        out.append(
            {
                "id": p["id"],
                "name": p["name"],
                "age": p["age"],
                "synthetic": True,
                "concerns": p["concerns"],
                "observations": obs,
                "documents": sorted(docs, key=lambda x: x["date"]),
                "events": events,
            }
        )
    return {"patients": out, "lab_dates": LAB_DATES}
