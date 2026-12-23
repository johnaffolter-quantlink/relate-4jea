"""Real, de-identified example data: NHANES 2017-2018 (CDC/NCHS, public domain).

Downloads nothing itself: pass the folder holding the .xpt files from
https://wwwn.cdc.gov/Nchs/Data/Nhanes/Public/2017/DataFiles/ (see FILES).

Produces two things:
  1. A reference population: survey-weighted percentiles by sex and age band for every measure, and a
     Spearman correlation matrix across systems (the real-data backdrop for the synthetic patients).
  2. A sample of adults as single-visit records in the engine's format, so the same rules run on real data.

De-identification on top of NCHS's own: the respondent number (SEQN) is dropped and replaced with a
random code; age is kept only as a 5-year band (eGFR is computed from exact age first, which NCHS
already top-codes at 80); no race, income, education, geography or interview dates are kept. Per the
NCHS data use agreement, nothing here attempts to identify anyone.
"""

from __future__ import annotations

import json
import math
import random
from pathlib import Path

import pandas as pd

FILES = [
    "DEMO_J",
    "GHB_J",
    "GLU_J",
    "INS_J",
    "BIOPRO_J",
    "ALB_CR_J",
    "TCHOL_J",
    "HDL_J",
    "TRIGLY_J",
    "CBC_J",
    "HSCRP_J",
    "VID_J",
    "FOLATE_J",
    "FERTIN_J",
    "DPQ_J",
    "BPX_J",
    "BMX_J",
    "DR1TOT_J",
    "SLQ_J",
]
# measure -> (file, variable, transform); transform takes the merged row
VARS = {
    "hba1c": ("GHB_J", "LBXGH"),
    "glucose_fasting": ("GLU_J", "LBXGLU"),
    "insulin_fasting": ("INS_J", "LBXIN"),
    "creatinine": ("BIOPRO_J", "LBXSCR"),
    "potassium": ("BIOPRO_J", "LBXSKSI"),
    "sodium": ("BIOPRO_J", "LBXSNASI"),
    "chloride": ("BIOPRO_J", "LBXSCLSI"),
    "co2": ("BIOPRO_J", "LBXSC3SI"),
    "bun": ("BIOPRO_J", "LBXSBU"),
    "calcium": ("BIOPRO_J", "LBXSCA"),
    "alt": ("BIOPRO_J", "LBXSATSI"),
    "urine_albumin": ("ALB_CR_J", "URXUMA"),
    "urine_creatinine": ("ALB_CR_J", "URXUCR"),
    "uacr": ("ALB_CR_J", "URDACT"),
    "total_chol": ("TCHOL_J", "LBXTC"),
    "hdl": ("HDL_J", "LBDHDD"),
    "ldl": ("TRIGLY_J", "LBDLDL"),
    "triglycerides": ("TRIGLY_J", "LBXTR"),
    "hgb": ("CBC_J", "LBXHGB"),
    "wbc": ("CBC_J", "LBXWBCSI"),
    "platelets": ("CBC_J", "LBXPLTSI"),
    "hs_crp": ("HSCRP_J", "LBXHSCRP"),
    "vit_d": ("VID_J", "LBXVIDMS"),
    "folate": ("FOLATE_J", "LBDRFO"),
    "ferritin": ("FERTIN_J", "LBXFER"),
    "weight": ("BMX_J", "BMXWT"),
    "bmi": ("BMX_J", "BMXBMI"),
    "waist": ("BMX_J", "BMXWAIST"),
    "pulse": ("BPX_J", "BPXPLS"),
    "sleep_hours": ("SLQ_J", "SLD012"),
    "diet_sodium": ("DR1TOT_J", "DR1TSODI"),
    "diet_potassium": ("DR1TOT_J", "DR1TPOTA"),
    "diet_carbs": ("DR1TOT_J", "DR1TCARB"),
    "diet_fiber": ("DR1TOT_J", "DR1TFIBE"),
}
DERIVED = {
    "vit_d": "LBXVIDMS nmol/L / 2.496 = ng/mL",
    "folate": "LBDRFO is red-cell folate (ng/mL); serum folate was not released for 2017-2018",
    "egfr": "CKD-EPI 2021 from LBXSCR, exact age (RIDAGEYR) and sex (RIAGENDR)",
    "homa_ir": "LBXGLU x LBXIN / 405",
    "sbp": "mean of BPXSY1-3",
    "dbp": "mean of BPXDI1-3",
    "phq9": "sum of DPQ010-DPQ090 (answers 7 and 9 = missing)",
    "diet_protein": "DR1TPROT g / BMXWT kg (one 24-hour recall)",
    "alcohol": "DR1TALCO g / 14 g per drink x 7 (one day scaled to a week)",
}
NOT_AVAILABLE = {
    "b12": "not measured in 2017-2018",
    "mma": "measured only 1999-2004",
    "homocysteine": "measured only 1999-2006",
    "testosterone": "2017-2018 file not public",
    "prolactin": "not in NHANES",
    "pth": "not in 2017-2018",
    "cortisol_am": "not in NHANES",
    "hrv_rmssd": "not in NHANES",
    "pwv": "not in NHANES",
    "free_t4": "thyroid only 2007-2012",
}


def ckd_epi_2021(scr, age, female):
    k, a = (0.7, -0.241) if female else (0.9, -0.302)
    r = scr / k
    return 142 * min(r, 1) ** a * max(r, 1) ** -1.2 * 0.9938**age * (1.012 if female else 1)


def load(raw: Path) -> pd.DataFrame:
    df = pd.read_sas(raw / "DEMO_J.xpt", format="xport")[["SEQN", "RIAGENDR", "RIDAGEYR", "WTMEC2YR", "RIDSTATR"]]
    for f in FILES[1:]:
        d = pd.read_sas(raw / f"{f}.xpt", format="xport")
        keep = ["SEQN"] + [v for (ff, v) in VARS.values() if ff == f]
        keep += {
            "DPQ_J": [f"DPQ0{i}0" for i in range(1, 10)],
            "BPX_J": [f"BPXSY{i}" for i in (1, 2, 3)] + [f"BPXDI{i}" for i in (1, 2, 3)],
            "DR1TOT_J": ["DR1TPROT", "DR1TALCO"],
            "GLU_J": ["WTSAF2YR"],
        }.get(f, [])
        df = df.merge(d[[c for c in dict.fromkeys(keep) if c in d.columns]], on="SEQN", how="left")
    df = df[(df.RIDAGEYR >= 20) & (df.RIDSTATR == 2)].copy()
    df["female"] = df.RIAGENDR == 2
    for m, (_, v) in VARS.items():
        df[m] = df[v]
    df["vit_d"] = df.LBXVIDMS / 2.496
    df["egfr"] = [ckd_epi_2021(s, a, f) if s == s else math.nan for s, a, f in zip(df.LBXSCR, df.RIDAGEYR, df.female)]
    df["homa_ir"] = df.LBXGLU * df.LBXIN / 405
    df["sbp"] = df[["BPXSY1", "BPXSY2", "BPXSY3"]].mean(axis=1)
    df["dbp"] = df[["BPXDI1", "BPXDI2", "BPXDI3"]].mean(axis=1)
    dpq = df[[f"DPQ0{i}0" for i in range(1, 10)]].where(lambda x: x <= 3)
    df["phq9"] = dpq.sum(axis=1, min_count=9)
    df["diet_protein"] = df.DR1TPROT / df.BMXWT
    df["alcohol"] = df.DR1TALCO / 14 * 7
    df.loc[df.dbp <= 0, "dbp"] = math.nan  # NHANES codes some diastolic readings as 0
    return df


MEASURES = list(VARS) + ["egfr", "homa_ir", "sbp", "dbp", "phq9", "diet_protein", "alcohol"]


def wq(x: pd.Series, w: pd.Series, qs) -> list[float]:
    ok = x.notna() & w.notna() & (w > 0)
    x, w = x[ok].to_numpy(), w[ok].to_numpy()
    if len(x) < 30:
        return []
    o = x.argsort()
    x, w = x[o], w[o]
    c = (w.cumsum() - 0.5 * w) / w.sum()
    return [round(float(pd.Series(x).iloc[min(len(x) - 1, int((c < q).sum()))]), 3) for q in qs]


def band(age: float) -> str:
    a = int(min(age, 80) // 10 * 10)
    return f"{a}-{a + 9}" if a < 80 else "80+"


def build(raw: Path, n_sample: int = 240, seed: int = 2018) -> dict:
    df = load(raw)
    qs = [0.05, 0.25, 0.5, 0.75, 0.95]
    ref = {}
    for m in MEASURES:
        w = df.WTSAF2YR if m in ("glucose_fasting", "insulin_fasting", "homa_ir") else df.WTMEC2YR
        ref[m] = {"all": wq(df[m], w, qs), "n": int(df[m].notna().sum())}
        for sex, sub in (("F", df[df.female]), ("M", df[~df.female])):
            for b in ("20-29", "30-39", "40-49", "50-59", "60-69", "70-79", "80+"):
                s = sub[[band(a) == b for a in sub.RIDAGEYR]]
                ref[m][f"{sex}{b}"] = wq(
                    s[m], s.WTSAF2YR if m in ("glucose_fasting", "insulin_fasting", "homa_ir") else s.WTMEC2YR, qs
                )
    corr_cols = [m for m in MEASURES if df[m].notna().sum() > 1500]
    corr = df[corr_cols].corr(method="spearman", min_periods=300).round(3)
    # sample: adults in the fasting subsample with the core labs, PHQ-9 and a diet recall
    core = [
        "hba1c",
        "glucose_fasting",
        "insulin_fasting",
        "creatinine",
        "uacr",
        "ldl",
        "hgb",
        "phq9",
        "diet_sodium",
        "sbp",
    ]
    pool = df.dropna(subset=core)
    rnd = random.Random(seed)
    idx = rnd.sample(list(pool.index), min(n_sample, len(pool)))
    people = []
    dec = {"egfr": 0, "homa_ir": 1, "sbp": 0, "dbp": 0, "phq9": 0, "diet_protein": 2, "alcohol": 0, "vit_d": 0}
    for k, i in enumerate(idx):
        r = pool.loc[i]
        code = f"N{k + 1:03d}"
        obs, lines = [], []
        for m in MEASURES:
            v = r[m]
            if v != v:
                continue
            v = round(float(v), dec.get(m, 2 if abs(v) < 10 else 1 if abs(v) < 100 else 0))
            src = DERIVED.get(m) or f"{VARS[m][0]}.{VARS[m][1]}"
            line = f"{m} {v}   [{src}]"
            obs.append(
                {
                    "id": f"{code}-{m}",
                    "measure": m,
                    "value": v,
                    "date": "2018-01-01",
                    "lo": None,
                    "hi": None,
                    "doc": f"{code}-nhanes",
                    "line": line,
                    "panel": "NHANES 2017-2018 exam",
                    "method": src,
                }
            )
            lines.append(line)
        people.append(
            {
                "id": code,
                "name": f"NHANES respondent {code}",
                "sex": "F" if r.female else "M",
                "age_band": band(r.RIDAGEYR),
                "age": None,
                "synthetic": False,
                "real": True,
                "concerns": [],
                "events": [],
                "shared": [],
                "cpms": [],
                "observations": obs,
                "documents": [
                    {
                        "id": f"{code}-nhanes",
                        "title": "NHANES 2017-2018 examination record",
                        "date": "2018-01-01",
                        "kind": "survey exam",
                        "text": f"NHANES 2017-2018 (CDC/NCHS), de-identified\nRespondent: {code}   Sex: "
                        f"{'F' if r.female else 'M'}   Age band: {band(r.RIDAGEYR)}\nExam period: 2017-2018 (date withheld)\n\n"
                        + "\n".join(lines)
                        + "\n",
                    }
                ],
            }
        )
    return {
        "source": "NHANES 2017-2018, CDC National Center for Health Statistics. Public domain. https://wwwn.cdc.gov/nchs/nhanes/",
        "files": FILES,
        "variables": {m: f"{f}.{v}" for m, (f, v) in VARS.items()},
        "derived": DERIVED,
        "not_available": NOT_AVAILABLE,
        "deidentification": __doc__.split("De-identification", 1)[1].split("\n\n")[0].strip(),
        "adults": int(len(df)),
        "fasting": int(df.glucose_fasting.notna().sum()),
        "reference": ref,
        "corr": {"cols": corr_cols, "m": corr.fillna(0).values.tolist()},
        "people": people,
    }


if __name__ == "__main__":
    from localguide.cliargs import paths

    src, dest = paths("python examples/nhanes.py <nhanes-dir> <out.json>", 2, 2)
    out = build(src)
    dest.write_text(json.dumps(out, separators=(",", ":")))
    print(out["adults"], "adults;", len(out["people"]), "sampled;", len(out["corr"]["cols"]), "measures correlated")
