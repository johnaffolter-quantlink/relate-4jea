"""Synthetic patients for the demo. Not real people; values are generated to exercise the rules.

Each patient has quarterly lab reports (2023 to 2026): six panels with accession, collection, receipt and
report times, specimen, method notes, lab flags (H/L, critical HH/LL) and comments, printed in the line
format the ingester parses. Creatinine and eGFR agree through CKD-EPI 2021; UACR is computed from urine
albumin and creatinine; LDL from the lipid panel. Home blood pressure is two readings a day (morning,
evening) on three days each month, with pulse. Plus medication start events and active conditions.
"""

from __future__ import annotations

import random

import systems

# reference ranges printed on the reports: (low, high, unit, name on the report)
RANGES = {
    "hba1c": (4.0, 5.6, "%", "HbA1c"),
    "glucose_fasting": (70, 99, "mg/dL", "Fasting glucose"),
    "egfr": (60, 120, "mL/min/1.73m2", "eGFR"),
    "creatinine": (0.6, 1.2, "mg/dL", "Creatinine"),
    "uacr": (0, 29, "mg/g", "UACR"),
    "potassium": (3.5, 5.0, "mmol/L", "Potassium"),
    "ldl": (0, 99, "mg/dL", "LDL"),
    "tsh": (0.4, 4.0, "mIU/L", "TSH"),
    "sodium": (136, 145, "mmol/L", "Sodium"),
    "chloride": (98, 107, "mmol/L", "Chloride"),
    "co2": (22, 29, "mmol/L", "CO2"),
    "bun": (7, 20, "mg/dL", "BUN"),
    "calcium": (8.6, 10.2, "mg/dL", "Calcium"),
    "total_chol": (0, 199, "mg/dL", "Total cholesterol"),
    "hdl": (40, 100, "mg/dL", "HDL"),
    "triglycerides": (0, 149, "mg/dL", "Triglycerides"),
    "non_hdl": (0, 129, "mg/dL", "Non HDL cholesterol"),
    "urine_albumin": (0, 30, "mg/L", "Urine albumin"),
    "urine_creatinine": (20, 320, "mg/dL", "Urine creatinine"),
    "hgb": (12.0, 15.5, "g/dL", "Hemoglobin"),
    "wbc": (4.0, 11.0, "10*3/uL", "WBC"),
    "platelets": (150, 400, "10*3/uL", "Platelets"),
}
HGB_MALE = (13.5, 17.5)
# report layout: panel, specimen, analytes in print order, method notes
PANELS = [
    (
        "Basic metabolic panel",
        "Serum",
        [
            "sodium",
            "potassium",
            "chloride",
            "co2",
            "bun",
            "creatinine",
            "glucose_fasting",
            "calcium",
            "egfr",
        ],
    ),
    ("Hemoglobin A1c", "Whole blood (EDTA)", ["hba1c"]),
    (
        "Lipid panel",
        "Serum, fasting",
        ["total_chol", "hdl", "triglycerides", "ldl", "non_hdl"],
    ),
    (
        "Urine albumin/creatinine",
        "Urine, random spot",
        ["urine_albumin", "urine_creatinine", "uacr"],
    ),
    (
        "Complete blood count (partial)",
        "Whole blood (EDTA)",
        ["hgb", "wbc", "platelets"],
    ),
    ("Thyroid", "Serum", ["tsh"]),
]
METHOD = {
    "egfr": "CKD-EPI 2021 creatinine equation, race-free",
    "uacr": "Calculated: urine albumin / urine creatinine",
    "ldl": "Calculated (Friedewald)",
    "non_hdl": "Calculated: total cholesterol minus HDL",
    "hba1c": "HPLC, NGSP certified",
    "creatinine": "Enzymatic, IDMS traceable",
}
CRITICAL = {
    "potassium": (2.8, 6.0),
    "sodium": (120, 160),
    "glucose_fasting": (40, 400),
    "hgb": (7.0, 20.0),
}
ORDERING = "M. Ellis, MD (synthetic)"
LAB = "Riverside Clinic Laboratory (synthetic)"
DECIMALS = {
    "hba1c": 1,
    "glucose_fasting": 0,
    "egfr": 0,
    "creatinine": 2,
    "uacr": 0,
    "potassium": 1,
    "ldl": 0,
    "tsh": 2,
    "sodium": 0,
    "chloride": 0,
    "co2": 0,
    "bun": 0,
    "calcium": 1,
    "total_chol": 0,
    "hdl": 0,
    "triglycerides": 0,
    "non_hdl": 0,
    "urine_albumin": 1,
    "urine_creatinine": 0,
    "hgb": 1,
    "wbc": 1,
    "platelets": 0,
}
NOISE = {
    "egfr": 1.2,
    "uacr": 4,
    "hba1c": 0.08,
    "glucose_fasting": 4,
    "potassium": 0.05,
    "creatinine": 0.02,
    "ldl": 3,
    "tsh": 0.1,
    "sodium": 1,
    "chloride": 1,
    "co2": 0.6,
    "calcium": 0.1,
    "hdl": 2,
    "triglycerides": 8,
    "hgb": 0.15,
    "wbc": 0.5,
    "platelets": 12,
    "ucr": 10,
}
LAB_DATES = [f"{y}-{m:02d}-{d:02d}" for y in (2023, 2024, 2025, 2026) for m, d in ((1, 12), (4, 10), (7, 11), (10, 9))]


def lerp(a, b, t):
    return a + (b - a) * t


def _patients():
    return [
        {
            "id": "p1",
            "sex": "F",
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
                "sodium": lambda t, d: 139,
                "chloride": lambda t, d: 104,
                "co2": lambda t, d: lerp(25.5, 22.5, t),
                "calcium": lambda t, d: 9.4,
                "hdl": lambda t, d: 48,
                "triglycerides": lambda t, d: 214 if d < "2024-01-20" else 168,
                "hgb": lambda t, d: lerp(13.1, 12.1, t),
                "wbc": lambda t, d: 7.2,
                "platelets": lambda t, d: 262,
                "ucr": lambda t, d: 112,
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
                "ldl": lambda t, d: 128 if d < "2024-01-20" else 86,
                "tsh": lambda t, d: 2.2,
            },
            "bp": (148, 134, 127, "2024-06-15"),
        },
        {
            "id": "p2",
            "sex": "M",
            "name": "Blake Okafor",
            "age": 47,
            "concerns": ["t2d"],
            "events": [("2023-03-05", "metformin", "Started metformin")],
            "curves": {
                "sodium": lambda t, d: 140,
                "chloride": lambda t, d: 102,
                "co2": lambda t, d: 25.5,
                "calcium": lambda t, d: 9.5,
                "hdl": lambda t, d: 42,
                "triglycerides": lambda t, d: lerp(196, 150, min(1, t / 0.4)),
                "hgb": lambda t, d: 14.8,
                "wbc": lambda t, d: 6.4,
                "platelets": lambda t, d: 241,
                "ucr": lambda t, d: 138,
                "egfr": lambda t, d: 94 + 2 * ((t * 5) % 1),
                "uacr": lambda t, d: 9 + 5 * ((t * 3) % 1),
                "hba1c": lambda t, d: lerp(7.6, 6.5, min(1, t / 0.4)),
                "glucose_fasting": lambda t, d: lerp(150, 104, min(1, t / 0.4)),
                "potassium": lambda t, d: 4.2,
                "ldl": lambda t, d: 94,
                "tsh": lambda t, d: 1.6,
            },
            "bp": (126, 124, 122, "2099-01-01"),
        },
        {
            "id": "p3",
            "sex": "F",
            "name": "Casey Moreau",
            "age": 72,
            "concerns": ["ckd", "htn"],
            "events": [
                ("2023-05-02", "ace_arb", "Started losartan (ARB)"),
                ("2025-08-01", "nsaid", "Started ibuprofen for knee pain"),
            ],
            "curves": {
                "sodium": lambda t, d: 137,
                "chloride": lambda t, d: lerp(105, 109, t),
                "co2": lambda t, d: (
                    lerp(22.5, 20.5, t / 0.7) if d < "2025-08-01" else lerp(20.0, 18.4, (t - 0.7) / 0.3)
                ),
                "calcium": lambda t, d: lerp(9.2, 8.7, t),
                "hdl": lambda t, d: 55,
                "triglycerides": lambda t, d: 124,
                "hgb": lambda t, d: lerp(11.9, 10.4, t),
                "wbc": lambda t, d: 6.9,
                "platelets": lambda t, d: 228,
                "ucr": lambda t, d: 74,
                "egfr": lambda t, d: lerp(38, 29, t / 0.7) if d < "2025-08-01" else lerp(28, 22, (t - 0.7) / 0.3),
                "uacr": lambda t, d: lerp(420, 720, t),
                "hba1c": lambda t, d: 5.6,
                "glucose_fasting": lambda t, d: 96,
                "potassium": lambda t, d: lerp(5.0, 5.7, t) + (0.4 if d == LAB_DATES[-1] else 0),
                "ldl": lambda t, d: 104,
                "tsh": lambda t, d: 3.1,
            },
            "bp": (152, 141, 138, "2023-05-02"),
        },
        {
            "id": "p4",
            "sex": "M",
            "name": "Devon Haas",
            "age": 55,
            "concerns": ["htn", "hld"],
            "events": [
                ("2024-05-14", "statin", "Started a statin"),
                ("2023-09-01", "ace_arb", "Started lisinopril (ACE inhibitor)"),
            ],
            "curves": {
                "sodium": lambda t, d: 141,
                "chloride": lambda t, d: 101,
                "co2": lambda t, d: 26,
                "calcium": lambda t, d: 9.6,
                "hdl": lambda t, d: 38,
                "triglycerides": lambda t, d: 244 if d < "2024-05-14" else 178,
                "hgb": lambda t, d: 15.1,
                "wbc": lambda t, d: 7.8,
                "platelets": lambda t, d: 276,
                "ucr": lambda t, d: 151,
                "egfr": lambda t, d: 80 - 3 * t,
                "uacr": lambda t, d: 12 + 10 * t,
                "hba1c": lambda t, d: 5.5,
                "glucose_fasting": lambda t, d: 92,
                "potassium": lambda t, d: 4.4 + 0.2 * t,
                "ldl": lambda t, d: 162 if d < "2024-05-14" else lerp(118, 94, min(1, (t - 0.45) / 0.3)),
                "tsh": lambda t, d: 2.0,
            },
            "bp": (146, 131, 124, "2023-09-01"),
        },
    ]


def ckd_epi_2021(scr: float, age: int, sex: str) -> float:
    """eGFR (mL/min/1.73m2) from serum creatinine, CKD-EPI 2021 (race-free)."""
    k, a = (0.7, -0.241) if sex == "F" else (0.9, -0.302)
    r = scr / k
    return 142 * min(r, 1) ** a * max(r, 1) ** -1.2 * 0.9938**age * (1.012 if sex == "F" else 1)


def creatinine_for(egfr: float, age: int, sex: str) -> float:
    lo, hi = 0.2, 15.0
    for _ in range(60):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if ckd_epi_2021(mid, age, sex) > egfr else (lo, mid)
    return (lo + hi) / 2


def _fmt(m, v):
    v = round(v, DECIMALS[m])
    return int(v) if DECIMALS[m] == 0 else v


def _flag(m, v, lo, hi):
    c = CRITICAL.get(m)
    if c and v <= c[0]:
        return "LL"
    if c and v >= c[1]:
        return "HH"
    if v > hi:
        return "H"
    if v < lo:
        return "L"
    return ""


def _clock(rnd, h0, h1):
    mins = rnd.randint(h0 * 60, h1 * 60)
    return f"{mins // 60:02d}:{mins % 60:02d}"


def _plus(hhmm, minutes):
    h, m = map(int, hhmm.split(":"))
    t = h * 60 + m + minutes
    return f"{t // 60:02d}:{t % 60:02d}"


def _days(d: str) -> int:
    y, m, dd = map(int, d.split("-"))
    return y * 372 + m * 31 + dd


def generate(seed: int = 7) -> dict:
    rnd = random.Random(seed)
    out = []
    acc = 400
    for p in _patients():
        obs, docs, n = [], [], 0
        sex = p["sex"]
        for i, d in enumerate(LAB_DATES):
            t = i / (len(LAB_DATES) - 1)
            age = p["age"] - (2026 - int(d[:4]))
            cv = p["curves"]

            def c(m, cv=cv, t=t, d=d):
                return cv[m](t, d) + rnd.uniform(-NOISE[m], NOISE[m])

            val = {
                k: c(k)
                for k in (
                    "sodium",
                    "potassium",
                    "chloride",
                    "co2",
                    "glucose_fasting",
                    "calcium",
                    "hba1c",
                    "hdl",
                    "triglycerides",
                    "ldl",
                    "hgb",
                    "wbc",
                    "platelets",
                    "tsh",
                )
            }
            scr = round(creatinine_for(cv["egfr"](t, d) + rnd.uniform(-1.2, 1.2), age, sex), 2)
            val["creatinine"] = scr
            val["egfr"] = ckd_epi_2021(scr, age, sex)
            val["bun"] = scr * (14 if p["id"] != "p3" else 19) + rnd.uniform(-2, 2)
            ldl, hdl, tg = (
                round(val["ldl"]),
                round(val["hdl"]),
                round(val["triglycerides"]),
            )
            val["ldl"], val["hdl"], val["triglycerides"] = ldl, hdl, tg
            val["total_chol"] = ldl + hdl + tg / 5
            val["non_hdl"] = round(val["total_chol"]) - hdl
            ucr = round(cv["ucr"](t, d) + rnd.uniform(-NOISE["ucr"], NOISE["ucr"]))
            target = cv["uacr"](t, d) + rnd.uniform(-4, 4)
            alb = round(max(0.5, target * ucr / 100), 1)
            val["urine_albumin"], val["urine_creatinine"] = alb, ucr
            val["uacr"] = alb / ucr * 100
            collected = _clock(rnd, 7, 8)
            received = _plus(collected, rnd.randint(25, 60))
            reported_same = _plus(received, rnd.randint(150, 300))
            acc += rnd.randint(40, 90)
            accession = f"RC{d[2:4]}-{acc:06d}"
            fasting_h = rnd.randint(9, 13)
            nxt = f"{d[:8]}{int(d[8:]) + 1:02d}"
            reported_urine = f"{nxt} {_clock(rnd, 9, 11)}"
            body, comments = [], []
            for panel, specimen, ms in PANELS:
                body.append("")
                body.append(f"{panel.upper()}   Specimen: {specimen}")
                for m in ms:
                    lo, hi, unit, alias = RANGES[m]
                    if m == "hgb" and sex == "M":
                        lo, hi = HGB_MALE
                    v = _fmt(m, max(0.0, val[m]))
                    flag = _flag(m, v, lo, hi)
                    line = f"{alias:<20}{v} {unit} ({lo:g}-{hi:g})" + (f" {flag}" if flag else "")
                    n += 1
                    obs.append(
                        {
                            "id": f"{p['id']}-{n}",
                            "measure": m,
                            "value": v,
                            "unit": unit,
                            "date": d,
                            "time": collected,
                            "lo": lo,
                            "hi": hi,
                            "flag": flag,
                            "panel": panel,
                            "specimen": specimen,
                            "method": METHOD.get(m, ""),
                            "accession": accession,
                            "reported": reported_urine if panel.startswith("Urine") else f"{d} {reported_same}",
                            "doc": f"{p['id']}-lab-{d}",
                            "line": line.strip(),
                        }
                    )
                    body.append(line)
                    if m in METHOD:
                        body.append(f"    Method: {METHOD[m]}")
                    if flag in ("HH", "LL"):
                        comments.append(
                            f"Critical value: {alias} {v} {unit} called to {ORDERING} at {_plus(received, 95)} "
                            "and read back."
                        )
            if val["egfr"] < 60:
                comments.append("eGFR under 60: interpret with UACR and repeat within 3 months to confirm chronicity.")
            docs.append(
                {
                    "id": f"{p['id']}-lab-{d}",
                    "title": f"Laboratory report {d}",
                    "date": d,
                    "kind": "lab report",
                    "accession": accession,
                    "collected": f"{d} {collected}",
                    "received": f"{d} {received}",
                    "reported": f"{d} {reported_same}; urine {reported_urine}",
                    "fasting_hours": fasting_h,
                    "ordering": ORDERING,
                    "lab": LAB,
                    "status": "Final",
                    "comments": comments,
                    "text": f"{LAB.upper()}{'FINAL REPORT':>34}\n"
                    f"Patient: {p['name']} (synthetic)   Sex: {sex}   Age at collection: {age}\n"
                    f"Accession: {accession}   Ordering: {ORDERING}\n"
                    f"Collected: {d} {collected}   Received: {d} {received}   Reported: {d} {reported_same}"
                    f" (urine {reported_urine})\n"
                    f"Fasting: yes, {fasting_h} h\n"
                    + "\n".join(body)
                    + ("\n\nCOMMENTS\n" + "\n".join(comments) if comments else "")
                    + "\n",
                }
            )
        start, after, late, change = p["bp"]
        bp_lines = {}
        for y in (2024, 2025, 2026):
            for mo in range(1, 13):
                for day in (18, 19, 20):
                    d = f"{y}-{mo:02d}-{day}"
                    if d > "2026-10-31":
                        continue
                    base = start if d < change else (after if d < "2025-06-01" else late)
                    for slot, (h0, h1, bump) in (
                        ("AM", (6, 7, 3)),
                        ("PM", (19, 21, -2)),
                    ):
                        tm = _clock(rnd, h0, h1)
                        sbp = int(round(base + bump + rnd.uniform(-5, 5)))
                        dbp = int(round((base + bump) * 0.6 + rnd.uniform(-3, 3)))
                        pulse = int(round(72 + rnd.uniform(-7, 7) - (4 if slot == "AM" else 0)))
                        row = f"{d},{tm},{sbp},{dbp},{pulse},left arm,seated"
                        for m, v in (("sbp", sbp), ("dbp", dbp), ("pulse", pulse)):
                            n += 1
                            obs.append(
                                {
                                    "id": f"{p['id']}-{n}",
                                    "measure": m,
                                    "value": v,
                                    "unit": "mmHg" if m != "pulse" else "/min",
                                    "date": d,
                                    "time": tm,
                                    "slot": slot,
                                    "lo": None,
                                    "hi": None,
                                    "flag": "",
                                    "panel": "Home blood pressure",
                                    "specimen": "Upper arm cuff, left arm, seated",
                                    "method": "Validated automated cuff; 2 readings a day on 3 days each month",
                                    "doc": f"{p['id']}-bp-{y}",
                                    "line": row,
                                }
                            )
                        bp_lines.setdefault(y, []).append(row)
        for y, ls in bp_lines.items():
            docs.append(
                {
                    "id": f"{p['id']}-bp-{y}",
                    "title": f"Home blood pressure log {y}",
                    "date": ls[-1][:10],
                    "kind": "home readings",
                    "text": "date,time,systolic,diastolic,pulse,arm,position\n" + "\n".join(ls) + "\n",
                }
            )
        glucose = {o["date"]: o["value"] for o in obs if o["measure"] == "glucose_fasting"}
        t0, t1 = _days(LAB_DATES[0]), _days(LAB_DATES[-1])
        sobs, sdocs, sev = systems.build(
            p["id"],
            p["name"],
            sex,
            LAB_DATES,
            glucose,
            lambda d, t0=t0, t1=t1: (_days(d) - t0) / (t1 - t0),
        )
        obs += sobs
        docs += sdocs
        evs = [{"date": d, "factor": f, "title": t, "kind": "start"} for d, f, t in p["events"]] + sev
        events = [
            dict(e, id=f"{p['id']}-e{i + 1}") for i, e in enumerate(sorted(evs, key=lambda e: (e["date"], e["factor"])))
        ]
        out.append(
            {
                "id": p["id"],
                "name": p["name"],
                "age": p["age"],
                "sex": sex,
                "synthetic": True,
                "concerns": p["concerns"],
                "observations": obs,
                "documents": sorted(docs, key=lambda x: x["date"]),
                "events": events,
            }
        )
    return {
        "patients": out,
        "lab_dates": LAB_DATES,
        "panels": [[a, b, c] for a, b, c in PANELS],
    }
