"""Systems data for the synthetic cohort: methylation, vitamins, insulin, HPA/HPT/HPTA axes, dopaminergic
tone, mood, sleep, biophysical measurements (HRV, pulse wave velocity, body composition) and diet.

Each patient has a narrative the values follow, so the rules, interaction edges and forecasts have
something real to find. Not real people; DEMO values.
"""

from __future__ import annotations

import random


def lerp(a, b, t):
    return a + (b - a) * max(0.0, min(1.0, t))


def step(d, when, before, after):
    return before if d < when else after


# measure: (lo, hi) by sex; None = no reference range printed
RANGES = {
    "homocysteine": ((0, 15), (0, 15)),
    "b12": ((232, 1245), (232, 1245)),
    "folate": ((5.9, 24.8), (5.9, 24.8)),
    "mma": ((87, 318), (87, 318)),
    "vit_d": ((30, 100), (30, 100)),
    "ferritin": ((15, 150), (30, 400)),
    "magnesium": ((1.7, 2.2), (1.7, 2.2)),
    "insulin_fasting": ((2.6, 24.9), (2.6, 24.9)),
    "homa_ir": ((0, 2.5), (0, 2.5)),
    "alt": ((7, 35), (7, 45)),
    "hs_crp": ((0, 3), (0, 3)),
    "pth": ((15, 65), (15, 65)),
    "cortisol_am": ((6.2, 19.4), (6.2, 19.4)),
    "free_t4": ((0.93, 1.7), (0.93, 1.7)),
    "free_t3": ((2.0, 4.4), (2.0, 4.4)),
    "testosterone": ((8, 48), (264, 916)),
    "shbg": ((24.6, 122), (16.5, 55.9)),
    "lh": ((15.9, 54), (1.7, 8.6)),
    "prolactin": ((4.8, 23.3), (4.0, 15.2)),
    "bmi": ((18.5, 24.9), (18.5, 24.9)),
    "waist": ((0, 88), (0, 102)),
    "phq9": ((0, 4), (0, 4)),
    "gad7": ((0, 4), (0, 4)),
    "sleep_hours": ((7, 9), (7, 9)),
    "diet_sodium": ((0, 2300), (0, 2300)),
    "diet_fiber": ((25, 60), (30, 70)),
    "alcohol": ((0, 7), (0, 14)),
}
DEC = {
    "homocysteine": 1,
    "b12": 0,
    "folate": 1,
    "mma": 0,
    "vit_d": 0,
    "ferritin": 0,
    "magnesium": 1,
    "insulin_fasting": 1,
    "homa_ir": 1,
    "alt": 0,
    "hs_crp": 1,
    "pth": 0,
    "cortisol_am": 1,
    "free_t4": 2,
    "free_t3": 1,
    "testosterone": 0,
    "shbg": 1,
    "lh": 1,
    "prolactin": 1,
    "weight": 1,
    "bmi": 1,
    "waist": 0,
    "phase_angle": 1,
    "grip": 0,
    "pwv": 1,
    "hrv_rmssd": 0,
    "resting_hr": 0,
    "sleep_hours": 1,
    "steps": 0,
    "phq9": 0,
    "gad7": 0,
    "diet_sodium": 0,
    "diet_potassium": 0,
    "diet_protein": 2,
    "diet_carbs": 0,
    "diet_fiber": 0,
    "alcohol": 0,
}
UNIT = {
    "homocysteine": "umol/L",
    "b12": "pg/mL",
    "folate": "ng/mL",
    "mma": "nmol/L",
    "vit_d": "ng/mL",
    "ferritin": "ng/mL",
    "magnesium": "mg/dL",
    "insulin_fasting": "uIU/mL",
    "homa_ir": "index",
    "alt": "U/L",
    "hs_crp": "mg/L",
    "pth": "pg/mL",
    "cortisol_am": "ug/dL",
    "free_t4": "ng/dL",
    "free_t3": "pg/mL",
    "testosterone": "ng/dL",
    "shbg": "nmol/L",
    "lh": "mIU/mL",
    "prolactin": "ng/mL",
    "weight": "kg",
    "bmi": "kg/m2",
    "waist": "cm",
    "phase_angle": "deg",
    "grip": "kg",
    "pwv": "m/s",
    "hrv_rmssd": "ms",
    "resting_hr": "/min",
    "sleep_hours": "h",
    "steps": "steps/day",
    "phq9": "score",
    "gad7": "score",
    "diet_sodium": "mg/day",
    "diet_potassium": "mg/day",
    "diet_protein": "g/kg/day",
    "diet_carbs": "g/day",
    "diet_fiber": "g/day",
    "alcohol": "drinks/week",
}
NAME = {
    "homocysteine": "Homocysteine",
    "b12": "Vitamin B12",
    "folate": "Folate",
    "mma": "Methylmalonic acid",
    "vit_d": "Vitamin D 25 OH",
    "ferritin": "Ferritin",
    "magnesium": "Magnesium",
    "insulin_fasting": "Fasting insulin",
    "homa_ir": "HOMA IR",
    "alt": "ALT",
    "hs_crp": "hs CRP",
    "pth": "PTH",
    "cortisol_am": "Cortisol",
    "free_t4": "Free T4",
    "free_t3": "Free T3",
    "testosterone": "Testosterone",
    "shbg": "SHBG",
    "lh": "LH",
    "prolactin": "Prolactin",
    "weight": "Weight",
    "bmi": "BMI",
    "waist": "Waist",
    "phase_angle": "Phase angle",
    "grip": "Grip strength",
    "pwv": "Pulse wave velocity",
    "hrv_rmssd": "HRV",
    "resting_hr": "Resting heart rate",
    "sleep_hours": "Sleep",
    "steps": "Steps",
    "phq9": "PHQ 9",
    "gad7": "GAD 7",
    "diet_sodium": "Dietary sodium",
    "diet_potassium": "Dietary potassium",
    "diet_protein": "Dietary protein",
    "diet_carbs": "Dietary carbohydrate",
    "diet_fiber": "Dietary fiber",
    "alcohol": "Alcohol",
}
NOISE = {
    "homocysteine": 0.6,
    "b12": 18,
    "folate": 0.6,
    "mma": 15,
    "vit_d": 2,
    "ferritin": 8,
    "magnesium": 0.08,
    "insulin_fasting": 1.2,
    "alt": 3,
    "hs_crp": 0.3,
    "pth": 6,
    "cortisol_am": 1.2,
    "free_t4": 0.05,
    "free_t3": 0.15,
    "testosterone": 18,
    "shbg": 2,
    "lh": 0.5,
    "prolactin": 1.2,
    "weight": 0.6,
    "waist": 1,
    "phase_angle": 0.1,
    "grip": 1,
    "pwv": 0.25,
    "hrv_rmssd": 2.5,
    "resting_hr": 2,
    "sleep_hours": 0.25,
    "steps": 500,
    "phq9": 1.2,
    "gad7": 1.0,
    "diet_sodium": 220,
    "diet_potassium": 220,
    "diet_protein": 0.06,
    "diet_carbs": 15,
    "diet_fiber": 2,
    "alcohol": 1.2,
}
EXT = [
    "homocysteine",
    "b12",
    "folate",
    "mma",
    "vit_d",
    "ferritin",
    "magnesium",
    "insulin_fasting",
    "homa_ir",
    "alt",
    "hs_crp",
    "pth",
    "cortisol_am",
    "free_t4",
    "free_t3",
    "testosterone",
    "shbg",
    "lh",
    "prolactin",
]
EXT_GROUPS = [
    ("Methylation", ["homocysteine", "b12", "folate", "mma"]),
    ("Vitamins and minerals", ["vit_d", "ferritin", "magnesium"]),
    ("Insulin and liver", ["insulin_fasting", "homa_ir", "alt", "hs_crp"]),
    ("Bone and mineral", ["pth"]),
    (
        "Endocrine axes: HPA, HPT, HPTA",
        ["cortisol_am", "free_t4", "free_t3", "testosterone", "shbg", "lh"],
    ),
    ("Dopaminergic marker", ["prolactin"]),
]
CLINIC = ["weight", "bmi", "waist", "phase_angle", "grip", "pwv"]
WEAR = ["hrv_rmssd", "resting_hr", "sleep_hours", "steps", "phq9", "gad7"]
DIET = [
    "diet_sodium",
    "diet_potassium",
    "diet_protein",
    "diet_carbs",
    "diet_fiber",
    "alcohol",
]
HEIGHT = {"p1": 1.66, "p2": 1.78, "p3": 1.60, "p4": 1.81}

PROFILES = {
    "p1": {  # T2D on metformin: B12 falls, MMA and homocysteine rise; vitamin D low until D3; insulin improves
        "events": [("2024-11-05", "vitamin_d3", "Started vitamin D3 2000 IU")],
        "genotype": [("2023-01-12", "mthfr_677ct", "MTHFR C677T genotype: CT (heterozygous)")],
        "c": {
            "b12": lambda t, d: lerp(430, 205, t),
            "mma": lambda t, d: lerp(210, 390, t),
            "homocysteine": lambda t, d: lerp(10.8, 16.2, t),
            "folate": lambda t, d: 9.5,
            "vit_d": lambda t, d: step(d, "2024-11-05", 18, lerp(26, 34, (t - 0.6) / 0.4)),
            "ferritin": lambda t, d: 88,
            "magnesium": lambda t, d: 1.9,
            "insulin_fasting": lambda t, d: step(
                d,
                "2025-03-10",
                lerp(19, 16, t / 0.55),
                lerp(14, 11.5, (t - 0.55) / 0.45),
            ),
            "alt": lambda t, d: lerp(38, 28, t),
            "hs_crp": lambda t, d: lerp(3.9, 2.5, t),
            "pth": lambda t, d: step(d, "2024-11-05", 72, 58),
            "cortisol_am": lambda t, d: 14,
            "free_t4": lambda t, d: 1.2,
            "free_t3": lambda t, d: 3.0,
            "testosterone": lambda t, d: 21,
            "shbg": lambda t, d: lerp(38, 46, t),
            "lh": lambda t, d: 28,
            "prolactin": lambda t, d: 12,
            "weight": lambda t, d: lerp(86, 80.5, t),
            "waist": lambda t, d: lerp(99, 93, t),
            "phase_angle": lambda t, d: 5.2,
            "grip": lambda t, d: 24,
            "pwv": lambda t, d: lerp(9.6, 10.5, t),
            "hrv_rmssd": lambda t, d: lerp(23, 29, t),
            "resting_hr": lambda t, d: lerp(76, 71, t),
            "sleep_hours": lambda t, d: 6.4,
            "steps": lambda t, d: lerp(5200, 6500, t),
            "phq9": lambda t, d: lerp(9, 6, t),
            "gad7": lambda t, d: 5,
            "diet_sodium": lambda t, d: step(d, "2024-06-15", 3400, 2700),
            "diet_potassium": lambda t, d: step(d, "2024-06-15", 2400, 3100),
            "diet_protein": lambda t, d: 1.0,
            "diet_carbs": lambda t, d: lerp(240, 190, t),
            "diet_fiber": lambda t, d: lerp(16, 22, t),
            "alcohol": lambda t, d: 3,
        },
    },
    "p2": {  # MTHFR TT, low folate: high homocysteine until L-methylfolate; insulin resistance with low testosterone; mood improves on bupropion
        "events": [
            ("2025-01-15", "methylfolate", "Started L-methylfolate 1 mg"),
            ("2025-09-02", "bupropion", "Started bupropion"),
        ],
        "genotype": [("2023-01-12", "mthfr_677tt", "MTHFR C677T genotype: TT (homozygous)")],
        "c": {
            "folate": lambda t, d: step(d, "2025-01-15", 5.0, 13.5),
            "b12": lambda t, d: 390,
            "mma": lambda t, d: 190,
            "homocysteine": lambda t, d: step(d, "2025-01-15", lerp(17.5, 19, t), lerp(14, 10.5, (t - 0.65) / 0.35)),
            "vit_d": lambda t, d: 27,
            "ferritin": lambda t, d: 160,
            "magnesium": lambda t, d: 2.0,
            "insulin_fasting": lambda t, d: lerp(24, 15, t),
            "alt": lambda t, d: lerp(48, 36, t),
            "hs_crp": lambda t, d: lerp(4.2, 3.1, t),
            "pth": lambda t, d: 44,
            "cortisol_am": lambda t, d: 17,
            "free_t4": lambda t, d: 1.25,
            "free_t3": lambda t, d: 3.3,
            "testosterone": lambda t, d: lerp(292, 250, t / 0.7) if t < 0.7 else lerp(250, 300, (t - 0.7) / 0.3),
            "shbg": lambda t, d: lerp(17, 15.5, t),
            "lh": lambda t, d: 3.0,
            "prolactin": lambda t, d: step(d, "2025-09-02", 9.5, 7.8),
            "weight": lambda t, d: lerp(105, 100, t),
            "waist": lambda t, d: lerp(112, 107, t),
            "phase_angle": lambda t, d: 6.4,
            "grip": lambda t, d: 44,
            "pwv": lambda t, d: 8.4,
            "hrv_rmssd": lambda t, d: lerp(31, 26, t / 0.8),
            "resting_hr": lambda t, d: 79,
            "sleep_hours": lambda t, d: step(d, "2025-09-02", 5.8, 6.6),
            "steps": lambda t, d: 4300,
            "phq9": lambda t, d: step(d, "2025-09-02", lerp(11, 15, t / 0.8), 7),
            "gad7": lambda t, d: step(d, "2025-09-02", 9, 6),
            "diet_sodium": lambda t, d: 3600,
            "diet_potassium": lambda t, d: 2500,
            "diet_protein": lambda t, d: 0.95,
            "diet_carbs": lambda t, d: lerp(300, 250, t),
            "diet_fiber": lambda t, d: 14,
            "alcohol": lambda t, d: 8,
        },
    },
    "p3": {  # CKD G3b to G4: PTH rises (CKD-MBD), anemia, prolactin up (clearance), stiff arteries, high-potassium diet on an ARB
        "events": [("2025-02-01", "vitamin_d3", "Started vitamin D3 1000 IU")],
        "genotype": [],
        "c": {
            "b12": lambda t, d: 520,
            "mma": lambda t, d: lerp(300, 380, t),
            "folate": lambda t, d: 11,
            "homocysteine": lambda t, d: lerp(14, 19, t),
            "vit_d": lambda t, d: step(d, "2025-02-01", 15, 24),
            "ferritin": lambda t, d: lerp(70, 52, t),
            "magnesium": lambda t, d: 2.3,
            "insulin_fasting": lambda t, d: 8,
            "alt": lambda t, d: 18,
            "hs_crp": lambda t, d: lerp(2.4, 4.6, t),
            "pth": lambda t, d: lerp(78, 152, t),
            "cortisol_am": lambda t, d: 16,
            "free_t4": lambda t, d: 1.1,
            "free_t3": lambda t, d: lerp(2.8, 2.2, t),
            "testosterone": lambda t, d: 14,
            "shbg": lambda t, d: 70,
            "lh": lambda t, d: lerp(30, 22, t),
            "prolactin": lambda t, d: lerp(19, 31, t),
            "weight": lambda t, d: lerp(64, 61, t),
            "waist": lambda t, d: 86,
            "phase_angle": lambda t, d: lerp(4.6, 3.9, t),
            "grip": lambda t, d: lerp(19, 16, t),
            "pwv": lambda t, d: lerp(11.6, 13.0, t),
            "hrv_rmssd": lambda t, d: lerp(19, 15, t),
            "resting_hr": lambda t, d: 74,
            "sleep_hours": lambda t, d: step(d, "2025-08-01", 6.3, 5.6),
            "steps": lambda t, d: step(d, "2025-08-01", 4100, 2900),
            "phq9": lambda t, d: step(d, "2025-08-01", 6, 11),
            "gad7": lambda t, d: 4,
            "diet_sodium": lambda t, d: 2900,
            "diet_potassium": lambda t, d: 3700,
            "diet_protein": lambda t, d: 1.3,
            "diet_carbs": lambda t, d: 200,
            "diet_fiber": lambda t, d: 21,
            "alcohol": lambda t, d: 1,
        },
    },
    "p4": {  # DASH lowers sodium and BP; walking raises HRV and lowers resting HR and insulin; alcohol down
        "events": [
            ("2024-02-10", "dash_diet", "Started a DASH-style diet"),
            ("2025-04-01", "exercise", "Started a walking program"),
        ],
        "genotype": [],
        "c": {
            "b12": lambda t, d: 480,
            "mma": lambda t, d: 170,
            "folate": lambda t, d: 12,
            "homocysteine": lambda t, d: 11,
            "vit_d": lambda t, d: 26,
            "ferritin": lambda t, d: 210,
            "magnesium": lambda t, d: 2.0,
            "insulin_fasting": lambda t, d: step(d, "2025-04-01", 13, lerp(11, 8, (t - 0.68) / 0.32)),
            "alt": lambda t, d: lerp(52, 33, t),
            "hs_crp": lambda t, d: lerp(4.0, 1.9, t),
            "pth": lambda t, d: 40,
            "cortisol_am": lambda t, d: 13,
            "free_t4": lambda t, d: 1.3,
            "free_t3": lambda t, d: 3.2,
            "testosterone": lambda t, d: lerp(395, 470, t),
            "shbg": lambda t, d: lerp(26, 31, t),
            "lh": lambda t, d: 4.6,
            "prolactin": lambda t, d: 8,
            "weight": lambda t, d: lerp(95, 89, t),
            "waist": lambda t, d: lerp(104, 97, t),
            "phase_angle": lambda t, d: 6.6,
            "grip": lambda t, d: lerp(42, 45, t),
            "pwv": lambda t, d: lerp(9.2, 8.7, t),
            "hrv_rmssd": lambda t, d: step(d, "2025-04-01", 30, lerp(33, 41, (t - 0.68) / 0.32)),
            "resting_hr": lambda t, d: step(d, "2025-04-01", 74, lerp(70, 63, (t - 0.68) / 0.32)),
            "sleep_hours": lambda t, d: 7.1,
            "steps": lambda t, d: step(d, "2025-04-01", 4200, lerp(7000, 9200, (t - 0.68) / 0.32)),
            "phq9": lambda t, d: 3,
            "gad7": lambda t, d: 2,
            "diet_sodium": lambda t, d: step(d, "2024-02-10", 4200, lerp(2900, 2200, (t - 0.3) / 0.5)),
            "diet_potassium": lambda t, d: step(d, "2024-02-10", 2300, 3500),
            "diet_protein": lambda t, d: 1.1,
            "diet_carbs": lambda t, d: 230,
            "diet_fiber": lambda t, d: step(d, "2024-02-10", 15, 28),
            "alcohol": lambda t, d: step(d, "2024-02-10", 11, 4),
        },
    },
}


def _fmt(m, v):
    v = round(max(0.0, v), DEC[m])
    return int(v) if DEC[m] == 0 else v


def build(
    pid: str,
    name: str,
    sex: str,
    lab_dates: list[str],
    glucose: dict,
    t_of,
    seed: int = 11,
):
    """Observations, documents and events for one patient. `glucose`: lab date -> fasting glucose (for HOMA-IR)."""
    rnd = random.Random(f"{seed}-{pid}")
    prof = PROFILES[pid]
    cv = prof["c"]
    obs, docs = [], []
    si = 1 if sex == "M" else 0

    def rng(m):
        r = RANGES.get(m)
        return r[si] if r else (None, None)

    def val(m, t, d):
        if m == "homa_ir":
            return None
        if m == "bmi":
            return None
        return cv[m](t, d) + rnd.uniform(-NOISE[m], NOISE[m])

    def mk(m, v, d, doc, line, panel, extra=None):
        lo, hi = rng(m)
        flag = "" if lo is None else ("H" if v > hi else "L" if v < lo else "")
        o = {
            "id": f"{pid}-s{len(obs) + 1}",
            "measure": m,
            "value": v,
            "unit": UNIT[m],
            "date": d,
            "lo": lo,
            "hi": hi,
            "flag": flag,
            "panel": panel,
            "doc": doc,
            "line": line,
        }
        o.update(extra or {})
        obs.append(o)
        return flag

    # extended panel: January and July reports
    for d in [x for x in lab_dates if x[5:7] in ("01", "07")]:
        t = t_of(d)
        doc = f"{pid}-ext-{d}"
        vals = {m: val(m, t, d) for m in EXT if m != "homa_ir"}
        ins = _fmt("insulin_fasting", vals["insulin_fasting"])
        vals["insulin_fasting"] = ins
        vals["homa_ir"] = glucose[d] * ins / 405
        body = []
        for g, ms in EXT_GROUPS:
            body += ["", g.upper()]
            for m in ms:
                v = _fmt(m, vals[m])
                lo, hi = rng(m)
                f = "" if lo is None else ("H" if v > hi else "L" if v < lo else "")
                line = f"{NAME[m]:<20}{v} {UNIT[m]} ({lo:g}-{hi:g})" + (f" {f}" if f else "")
                mk(
                    m,
                    v,
                    d,
                    doc,
                    line.strip(),
                    g,
                    {
                        "specimen": "Serum" if m != "homa_ir" else "Calculated",
                        "method": "Calculated: fasting glucose x insulin / 405" if m == "homa_ir" else "",
                    },
                )
                body.append(line)
                if m == "homa_ir":
                    body.append(f"    Method: glucose {glucose[d]} mg/dL x insulin {ins} uIU/mL / 405")
        if sex == "F":
            body.append("    Note: female reference ranges; LH range is postmenopausal.")
        docs.append(
            {
                "id": doc,
                "title": f"Extended panel {d}",
                "date": d,
                "kind": "extended panel",
                "text": f"RIVERSIDE CLINIC LABORATORY (SYNTHETIC)   EXTENDED PANEL   FINAL\nPatient: {name} (synthetic)   Sex: {sex}\n"
                f"Collected: {d} 07:30   Fasting: yes\n" + "\n".join(body) + "\n",
            }
        )
    # clinic biophysical measurements at every lab visit
    for d in lab_dates:
        t = t_of(d)
        doc = f"{pid}-clinic-{d}"
        w = _fmt("weight", val("weight", t, d))
        rows = {"weight": w, "bmi": _fmt("bmi", w / HEIGHT[pid] ** 2)}
        for m in ("waist", "phase_angle", "grip"):
            rows[m] = _fmt(m, val(m, t, d))
        if d[5:7] == "01":
            rows["pwv"] = _fmt("pwv", val("pwv", t, d))
        lines = []
        for m, v in rows.items():
            lo, hi = rng(m)
            line = f"{NAME[m]:<20}{v} {UNIT[m]}" + (f" ({lo:g}-{hi:g})" if lo is not None else "")
            mk(
                m,
                v,
                d,
                doc,
                line.strip(),
                "Clinic biophysical",
                {
                    "method": {
                        "phase_angle": "Bioimpedance at 50 kHz",
                        "grip": "Handgrip dynamometer, best of 3, dominant hand",
                        "pwv": "Applanation tonometry, carotid to femoral",
                        "bmi": f"Weight / height^2, height {HEIGHT[pid]} m",
                    }.get(m, "")
                },
            )
            lines.append(line)
        docs.append(
            {
                "id": doc,
                "title": f"Clinic measurements {d}",
                "date": d,
                "kind": "clinic measurements",
                "text": f"CLINIC VISIT MEASUREMENTS (SYNTHETIC)\nPatient: {name} (synthetic)   Date: {d}\n\n"
                + "\n".join(lines)
                + "\n",
            }
        )
    # monthly wearable + questionnaires (28th) and food records (25th), 2024 onward
    for y in (2024, 2025, 2026):
        wl, dl = [], []
        for mo in range(1, 13):
            for day, ms, buf, panel in (
                (28, WEAR, wl, "Wearable and questionnaires"),
                (25, DIET, dl, "3-day food record"),
            ):
                d = f"{y}-{mo:02d}-{day}"
                if d > "2026-10-31":
                    continue
                t = t_of(d)
                vals = [_fmt(m, val(m, t, d)) for m in ms]
                row = d + "," + ",".join(str(v) for v in vals)
                doc = f"{pid}-{'wear' if day == 28 else 'diet'}-{y}"
                for m, v in zip(ms, vals):
                    mk(
                        m,
                        v,
                        d,
                        doc,
                        row,
                        panel,
                        {
                            "method": {
                                "hrv_rmssd": "Wrist PPG, nightly RMSSD, 30-day mean",
                                "resting_hr": "Wrist PPG, 30-day mean",
                                "sleep_hours": "Actigraphy, 30-day mean",
                                "steps": "Accelerometer, 30-day mean",
                                "phq9": "PHQ-9, self-report",
                                "gad7": "GAD-7, self-report",
                            }.get(m, "3-day food record, daily mean")
                        },
                    )
                buf.append(row)
        docs.append(
            {
                "id": f"{pid}-wear-{y}",
                "title": f"Wearable and questionnaire summary {y}",
                "date": wl[-1][:10],
                "kind": "wearable",
                "text": "date," + ",".join(WEAR) + "\n" + "\n".join(wl) + "\n",
            }
        )
        docs.append(
            {
                "id": f"{pid}-diet-{y}",
                "title": f"Food record summary {y}",
                "date": dl[-1][:10],
                "kind": "food record",
                "text": "date," + ",".join(DIET) + "\n" + "\n".join(dl) + "\n",
            }
        )
    events = [{"date": d, "factor": f, "title": tt, "kind": "start"} for d, f, tt in prof["events"]]
    events += [{"date": d, "factor": f, "title": tt, "kind": "genotype"} for d, f, tt in prof["genotype"]]
    if prof["genotype"]:
        d, f, tt = prof["genotype"][0]
        docs.append(
            {
                "id": f"{pid}-geno",
                "title": "Genotype report: MTHFR",
                "date": d,
                "kind": "genotype",
                "text": f"MOLECULAR GENETICS (SYNTHETIC)\nPatient: {name} (synthetic)\nGene: MTHFR   Variant: c.665C>T (C677T, rs1801133)\n"
                f"Result: {tt.split(': ')[1]}\nMethod: targeted genotyping\n"
                "Interpretation: reduced enzyme activity; homocysteine depends more on folate status.\n",
            }
        )
    return obs, docs, events
