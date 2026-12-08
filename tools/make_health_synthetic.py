"""Generate a SYNTHETIC clinical-guideline graph (no patient data, no real clinical claims).

Every id and sentence is invented. Only the ICD-10-CM category codes and their short titles are real public identifiers.
Seeded and deterministic: python3 tools/make_health_synthetic.py
"""

import json
import pathlib
import random

rnd = random.Random(11)
CODES = {
    "E11": "Type 2 diabetes mellitus",
    "I10": "Essential (primary) hypertension",
    "J45": "Asthma",
    "N18": "Chronic kidney disease",
    "F32": "Depressive episode",
    "M54": "Dorsalgia",
}
ACTIONS = ["screen", "start therapy", "recheck", "refer", "adjust dose", "counsel", "monitor"]
studies, recs, orders, guides = [], [], [], []
for gi, (code, title) in enumerate(CODES.items()):
    g = f"SYNTH-GL-{gi + 1:02d}"
    guides.append(
        {
            "id": g,
            "title": f"Synthetic guideline for {title}",
            "icd10": code,
            "version": rnd.choice([1, 2, 3]),
            "synthetic": True,
        }
    )
    for ri in range(4):
        rid = f"{g}-R{ri + 1}"
        sids = []
        for _ in range(rnd.choice([1, 2, 2, 3])):
            sid = f"SYNTH-ST-{len(studies) + 1:03d}"
            studies.append(
                {
                    "id": sid,
                    "title": f"Synthetic trial {len(studies) + 1}",
                    "year": rnd.randint(2008, 2025),
                    "retracted": rnd.random() < 0.08,
                    "synthetic": True,
                }
            )
            sids.append(sid)
        recs.append(
            {
                "id": rid,
                "guideline": g,
                "text": f"Synthetic recommendation: {rnd.choice(ACTIONS)} for patients in the {title.lower()} group.",
                "status": rnd.choices(["active", "superseded", "withdrawn"], [8, 1, 1])[0],
                "strength": rnd.choice(["strong", "weak"]),
                "studies": sids,
                "synthetic": True,
            }
        )
for oi in range(14):
    oid = f"SYNTH-OS-{oi + 1:02d}"
    rr = rnd.sample(recs, rnd.choice([1, 2, 3]))
    orders.append(
        {"id": oid, "title": f"Synthetic order set {oi + 1}", "recs": [r["id"] for r in rr], "synthetic": True}
    )
sup = [(a["id"], b["id"]) for a, b in zip(recs[::5], recs[1::5]) if a["guideline"] == b["guideline"]]
out = {
    "note": "SYNTHETIC DATA. No real patients, no real clinical claims.",
    "icd10": CODES,
    "guidelines": guides,
    "recommendations": recs,
    "studies": studies,
    "order_sets": orders,
    "supersedes": [{"new": a, "old": b} for a, b in sup],
}
p = pathlib.Path(__file__).resolve().parents[1] / "data" / "health" / "synthetic.json"
p.write_text(json.dumps(out, indent=1))
print(len(recs), "recs", len(studies), "studies", len(orders), "order sets ->", p)
