"""Validate the Mayo MGUS M-spike factor on real de-identified data.

Data: `mgus2` from the R survival package (LGPL >= 2), 1,384 people with MGUS seen at Mayo Clinic,
identifiers removed and ages and follow-up rounded by the package authors. It has M-spike but not
isotype or light chains, so only the M-spike factor of the Mayo model can be tested here.

The cut point is read from the rule file, so this checks the rule the engine runs, not a copy of it.
Cumulative incidence of progression treats death as a competing risk (Aalen-Johansen).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pyreadr
import yaml
from lifelines import AalenJohansenFitter

ROOT = Path(__file__).resolve().parents[1]


def cut_from_rules() -> float:
    d = yaml.safe_load((ROOT / "localguide/ontology/rules_myeloma.yaml").read_text())
    rules = [r for r in d["layers"][7]["rules"] if r["id"].startswith("mm_mgus_1")]
    gs = {g for r in rules for g in r["guard"] if g.startswith("?M")}
    assert len(gs) == 1, gs
    return float(gs.pop().split(">=")[1])


def main(rda: str):
    m = pyreadr.read_r(rda)["mgus2"].dropna(subset=["mspike"])
    cut = cut_from_rules()
    # event: 1 progression, 2 death before progression, 0 censored; time in years
    ev = np.where(m["pstat"] == 1, 1, np.where(m["death"] == 1, 2, 0))
    t = np.where(m["pstat"] == 1, m["ptime"], m["futime"]) / 12.0
    out = {
        "source": "R survival package 3.8-13, dataset mgus2 (Mayo Clinic; Kyle RA)",
        "n": len(m),
        "cut_g_dl": cut,
        "groups": {},
    }
    for name, mask in (("below", m["mspike"] < cut), ("at_or_above", m["mspike"] >= cut)):
        aj = AalenJohansenFitter(calculate_variance=True, seed=2026)
        aj.fit(t[mask], ev[mask], event_of_interest=1)
        cif = aj.cumulative_density_
        ci = aj.confidence_interval_cumulative_density_

        def at(y, cif=cif, ci=ci):
            i = cif.index[cif.index <= y]
            k = i[-1] if len(i) else cif.index[0]
            return round(float(cif.loc[k].iloc[0]) * 100, 1), [round(float(x) * 100, 1) for x in ci.loc[k]]

        curve = [[round(float(x), 2), round(float(v) * 100, 2)] for x, v in zip(cif.index, cif.iloc[:, 0])][::5]
        out["groups"][name] = {
            "n": int(mask.sum()),
            "progressed": int((ev[mask] == 1).sum()),
            "died_first": int((ev[mask] == 2).sum()),
            "cif_10y": at(10),
            "cif_20y": at(20),
            "curve": curve,
        }
    lo, hi = out["groups"]["below"]["cif_20y"][0], out["groups"]["at_or_above"]["cif_20y"][0]
    out["check"] = {
        "claim": "M-spike at or above the cut carries higher progression risk (Mayo model factor)",
        "holds": hi > lo,
        "ratio_20y": round(hi / lo, 2) if lo else None,
    }
    return out


if __name__ == "__main__":
    res = main(sys.argv[1] if len(sys.argv) > 1 else "/home/claude/mm_raw/cancer.rda")
    print(
        json.dumps(
            {k: v for k, v in res.items()}
            | {"groups": {g: {k: v for k, v in d.items() if k != "curve"} for g, d in res["groups"].items()}},
            indent=1,
        )
    )
