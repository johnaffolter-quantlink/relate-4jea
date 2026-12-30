"""Clean, align and run the engine on real de-identified patients: MMRF CoMMpass (GDC open-access clinical tier).

Steps, each logged with counts so a reader can see what was dropped and why:
  1. parse   cases, demographics, diagnoses (ISS as recorded), treatment lines and agents, follow-ups with labs
  2. convert SI units to the units the rules use (g/dL, mg/dL, mg/L, U/L); every factor is listed in UNITS
  3. clean   drop values outside physiological limits (LIMITS) and duplicate same-day results
  4. align   baseline = the earliest follow-up within 60 days of index with each lab; map labs to rule measures
  5. run     the engine's ISS rule on baseline beta-2 microglobulin and albumin, through the real rule base
  6. check   agreement with the ISS the registry recorded (Cohen's kappa), survival by computed ISS (log-rank),
             and how many of these patients common trial eligibility limits would have excluded

eGFR uses CKD-EPI 2021 (no race term) because weight, needed for Cockcroft-Gault creatinine clearance, is not in
the open tier; trials mostly state clearance, so the eGFR cut points are an approximation and labelled as such.
"""

from __future__ import annotations

import glob
import json
import math
from collections import Counter, defaultdict
from pathlib import Path

from ..stable import top

UNITS = {  # GDC lab name -> (rule measure, factor to rule unit, rule unit)
    "Hemoglobin": ("hgb", 1.611, "g/dL"),  # mmol/L (Fe4) -> g/dL
    "Creatinine": ("creatinine", 1 / 88.42, "mg/dL"),  # umol/L
    "Calcium": ("calcium", 4.008, "mg/dL"),  # mmol/L
    "Albumin": ("albumin", 0.1, "g/dL"),  # g/L
    "Beta 2 Microglobulin": ("b2m", 1.0, "mg/L"),  # mcg/mL == mg/L
    "Lactate Dehydrogenase": ("ldh", 60.0, "U/L"),  # ukat/L
    "M Protein": ("mspike", 1.0, "g/dL"),
    "Serum Free Immunoglobulin Light Chain, Kappa": ("flc_kappa", 10.0, "mg/L"),  # mg/dL
    "Serum Free Immunoglobulin Light Chain, Lambda": ("flc_lambda", 10.0, "mg/L"),
    "Platelets": ("platelets", 1.0, "10^9/L"),
    "Absolute Neutrophil": ("anc", 1.0, "10^9/L"),
}
LIMITS = {
    "hgb": (3, 22),
    "creatinine": (0.2, 20),
    "calcium": (5, 20),
    "albumin": (1, 6.5),
    "b2m": (0.3, 100),
    "ldh": (30, 5000),
    "mspike": (0, 15),
    "flc_kappa": (0.1, 100000),
    "flc_lambda": (0.1, 100000),
    "platelets": (1, 1500),
    "anc": (0, 100),
}
BASELINE_DAYS = 60


def egfr_ckd_epi_2021(cr: float, age: float, female: bool) -> float:
    k, a = (0.7, -0.241) if female else (0.9, -0.302)
    return 142 * min(cr / k, 1) ** a * max(cr / k, 1) ** -1.2 * 0.9938**age * (1.012 if female else 1)


def load(raw: Path) -> tuple[list[dict], dict]:
    cases = [
        h for f in sorted(glob.glob(str(raw / "gdc/*.json"))) for h in json.loads(Path(f).read_text())["data"]["hits"]
    ]
    log = Counter()
    people = []
    for c in cases:
        dem = c.get("demographic") or {}
        dx = (c.get("diagnoses") or [{}])[0]
        labs = defaultdict(dict)  # measure -> day -> value
        ecog = {}
        for f in c.get("follow_ups") or []:
            day = f.get("days_to_follow_up")
            if day is None:
                log["follow-up without a day: skipped"] += 1
                continue
            if f.get("ecog_performance_status") not in (None, "Unknown", "Not Reported"):
                ecog[day] = f["ecog_performance_status"]
            for m in f.get("molecular_tests") or []:
                name, v = m.get("laboratory_test"), m.get("test_value")
                if name not in UNITS or v is None:
                    continue
                meas, fac, _ = UNITS[name]
                x = float(v) * fac
                lo, hi = LIMITS[meas]
                if not lo <= x <= hi:
                    log[f"{meas}: outside {lo}-{hi}, dropped"] += 1
                    continue
                if day in labs[meas]:
                    log[f"{meas}: second value same day, first kept"] += 1
                    continue
                labs[meas][day] = round(x, 3)
                log[f"{meas}: kept"] += 1
        tr = []
        for t in dx.get("treatments") or []:
            if t.get("therapeutic_agents") and t.get("treatment_or_therapy") == "yes":
                tr.append(
                    {
                        "line": t.get("regimen_or_line_of_therapy"),
                        "agent": t["therapeutic_agents"],
                        "start": t.get("days_to_treatment_start"),
                    }
                )
        age_days = dx.get("age_at_diagnosis")
        dead = dem.get("vital_status") == "Dead"
        t_end = dem.get("days_to_death") if dead else dx.get("days_to_last_follow_up")
        people.append(
            {
                "id": c["submitter_id"],
                "age": round(age_days / 365.25, 1) if age_days else dem.get("age_at_index"),
                "sex": dem.get("sex_at_birth") or dem.get("gender"),
                "race": dem.get("race"),
                "ethnicity": dem.get("ethnicity"),
                "iss_recorded": dx.get("iss_stage"),
                "dead": dead,
                "os_days": t_end,
                "labs": {k: dict(sorted(v.items())) for k, v in labs.items()},
                "ecog": dict(sorted(ecog.items())),
                "treatments": tr,
            }
        )
    return people, dict(log)


def baseline(p: dict, meas: str):
    s = [(d, v) for d, v in p["labs"].get(meas, {}).items() if d <= BASELINE_DAYS]
    return s[0][1] if s else None


def km(times, events):
    from lifelines import KaplanMeierFitter

    k = KaplanMeierFitter().fit(times, events)
    s = k.survival_function_
    return [[round(float(t) / 365.25, 2), round(float(v), 4)] for t, v in zip(s.index, s.iloc[:, 0])][::4], (
        None if math.isinf(k.median_survival_time_) else round(float(k.median_survival_time_) / 365.25, 2)
    )


def analyze(raw: Path, rb) -> dict:
    from lifelines.statistics import multivariate_logrank_test
    from sklearn.metrics import cohen_kappa_score

    from localguide.reasoning import evaluate, to_int

    people, log = load(raw)
    rows = []
    for p in people:
        b = {
            m: baseline(p, m)
            for m in ("b2m", "albumin", "hgb", "calcium", "creatinine", "mspike", "ldh", "flc_kappa", "flc_lambda")
        }
        iss = None
        if b["b2m"] is not None and b["albumin"] is not None:
            out = evaluate(
                rb, [("dx", "b2m", to_int(round(b["b2m"], 3))), ("dx", "albumin", to_int(round(b["albumin"], 3)))]
            )
            iss = next((f[1] // 1000 for f in out if f[0] == "mm_iss"), None)
        eg = None
        if b["creatinine"] and p["age"] and p["sex"] in ("male", "female"):
            eg = round(egfr_ckd_epi_2021(b["creatinine"], p["age"], p["sex"] == "female"), 1)
        ratio = None
        if b["flc_kappa"] and b["flc_lambda"]:
            k, lam = b["flc_kappa"], b["flc_lambda"]
            ratio = round(max(k, lam) / max(min(k, lam), 0.1), 2)
        rows.append(
            {
                **{k: p[k] for k in ("id", "age", "sex", "race", "iss_recorded", "dead", "os_days")},
                "base": b,
                "iss_engine": iss,
                "egfr": eg,
                "flc_ratio": ratio,
                "lines": len({t["line"] for t in p["treatments"] if t["line"]}),
                "ecog0": next(iter(p["ecog"].values()), None),
            }
        )
    # agreement between computed and recorded ISS
    pairs = [
        (r["iss_engine"], {"I": 1, "II": 2, "III": 3}[r["iss_recorded"]])
        for r in rows
        if r["iss_engine"] and r["iss_recorded"] in ("I", "II", "III")
    ]
    conf = Counter(pairs)
    kappa = cohen_kappa_score([a for a, _ in pairs], [b for _, b in pairs]) if pairs else None
    agree = sum(a == b for a, b in pairs) / len(pairs) if pairs else None
    # survival by engine ISS
    surv = {}
    sv = [r for r in rows if r["iss_engine"] and r["os_days"] is not None and r["os_days"] > 0]
    for s in (1, 2, 3):
        g = [r for r in sv if r["iss_engine"] == s]
        curve, med = km([r["os_days"] for r in g], [r["dead"] for r in g])
        surv[s] = {"n": len(g), "deaths": sum(r["dead"] for r in g), "median_years": med, "curve": curve}
    lr = multivariate_logrank_test([r["os_days"] for r in sv], [r["iss_engine"] for r in sv], [r["dead"] for r in sv])
    # who common trial limits would exclude, at baseline
    have_age = [r for r in rows if r["age"]]
    have_eg = [r for r in rows if r["egfr"] is not None]
    excl = {
        "age over 65": [sum(r["age"] > 65 for r in have_age), len(have_age)],
        "age over 70": [sum(r["age"] > 70 for r in have_age), len(have_age)],
        "age over 75": [sum(r["age"] > 75 for r in have_age), len(have_age)],
        "eGFR under 30": [sum(r["egfr"] < 30 for r in have_eg), len(have_eg)],
        "eGFR under 40": [sum(r["egfr"] < 40 for r in have_eg), len(have_eg)],
        "eGFR under 50": [sum(r["egfr"] < 50 for r in have_eg), len(have_eg)],
        "ECOG 3 or worse": [
            sum(str(r["ecog0"]) in ("3", "4") for r in rows if r["ecog0"]),
            sum(1 for r in rows if r["ecog0"]),
        ],
    }
    crab = {
        "hemoglobin under 10 g/dL": [
            sum(r["base"]["hgb"] < 10 for r in rows if r["base"]["hgb"]),
            sum(1 for r in rows if r["base"]["hgb"]),
        ],
        "calcium over 11 mg/dL": [
            sum(r["base"]["calcium"] > 11 for r in rows if r["base"]["calcium"]),
            sum(1 for r in rows if r["base"]["calcium"]),
        ],
        "creatinine over 2 mg/dL": [
            sum(r["base"]["creatinine"] > 2 for r in rows if r["base"]["creatinine"]),
            sum(1 for r in rows if r["base"]["creatinine"]),
        ],
        "light-chain ratio 100 or more": [
            sum(r["flc_ratio"] >= 100 for r in rows if r["flc_ratio"]),
            sum(1 for r in rows if r["flc_ratio"]),
        ],
    }
    agents = Counter()  # patients who received each agent in the first line (not treatment records)
    for p in people:
        agents.update({t["agent"] for t in p["treatments"] if t["line"] == "First line of therapy"})
    ages = sorted(r["age"] for r in have_age)
    return {
        "source": "MMRF CoMMpass, NCI Genomic Data Commons open-access clinical data (project MMRF-COMMPASS)",
        "n": len(rows),
        "cleaning": dict(sorted(log.items())),
        "units": {k: list(v) for k, v in UNITS.items()},
        "limits": LIMITS,
        "baseline_days": BASELINE_DAYS,
        "demographics": {
            "median_age": ages[len(ages) // 2],
            "sex": Counter(r["sex"] for r in rows),
            "race": Counter(r["race"] for r in rows),
            "dead": sum(r["dead"] for r in rows),
        },
        "iss_check": {
            "pairs": len(pairs),
            "agreement": round(agree, 3) if agree else None,
            "kappa": round(kappa, 3) if kappa is not None else None,
            "confusion": [[a, b, n] for (a, b), n in sorted(conf.items())],
            "missing_b2m_or_albumin": sum(1 for r in rows if r["iss_engine"] is None),
        },
        "survival_by_engine_iss": surv,
        "logrank_p": float(lr.p_value),
        "trial_limits_excluding": excl,
        "crab_at_baseline": crab,
        "first_line_agents": top(agents, 15),
    }


if __name__ == "__main__":
    import yaml

    from localguide.cliargs import paths
    from localguide.reasoning import RuleBase

    root = Path(__file__).resolve().parents[1] / "ontology"
    rb = RuleBase.from_files(
        yaml.safe_load((root / "rules.yaml").read_text()), yaml.safe_load((root / "rules_myeloma.yaml").read_text())
    )
    src, dest = paths("python -m localguide.research.commpass <commpass-dir> <out.json>", 2, 2)
    out = analyze(src, rb)
    dest.write_text(json.dumps(out, default=dict))
    print(
        json.dumps(
            {
                k: out[k]
                for k in ("n", "iss_check", "logrank_p", "trial_limits_excluding", "crab_at_baseline", "demographics")
            },
            default=dict,
            indent=1,
        )[:3000]
    )
    print({s: (v["n"], v["deaths"], v["median_years"]) for s, v in out["survival_by_engine_iss"].items()})
