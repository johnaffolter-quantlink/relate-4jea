"""Build the explorer's myeloma data: every snapshot of the four synthetic courses, Lean checks, evidence matches,
the claims ledger, the real-data validation and the research graph summary.

  python examples/build_myeloma.py [RESEARCH_JSON] [MGUS_RDA]

Writes examples/site/data/myeloma.json and examples/site/data/research.json.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "examples"))

from localguide.evidence import latest_values, match  # noqa: E402
from localguide.live import facts_from_records, snapshot  # noqa: E402
from localguide.reasoning import (  # noqa: E402
    RuleBase,
    check_partition,
    partitions,
)
from myeloma import PACK, generate  # noqa: E402

DATA = ROOT / "examples/site/data"
LEAN = Path.home() / ".elan/bin/lean"
KEEP = (
    "mm_dx",
    "mm_mde",
    "mm_resp_2016",
    "mm_resp_2026",
    "mm_smm_risk",
    "mm_mgus_risk",
    "mm_iss",
    "mm_riss",
    "mm_r2iss",
    "mm_ims",
    "mm_pd",
    "mm_anemia",
    "mm_ca",
    "mm_renal",
    "mm_bone",
    "mm_bmpc60",
    "mm_flc100",
    "mm_mri",
    "mm_track",
    "mm_line",
)


def lean_check(text: str, tmp: Path, name: str) -> dict:
    f = tmp / f"{name}.lean"
    f.write_text(text)
    if not LEAN.exists():
        return {"checked": False}
    t = time.time()
    r = subprocess.run([str(LEAN), str(f)], capture_output=True, text=True, timeout=900, check=False)
    errs = [x for x in (r.stdout + r.stderr).splitlines() if ": error" in x]
    return {
        "checked": True,
        "ok": r.returncode == 0,
        "seconds": round(time.time() - t, 1),
        "theorems": text.count("\ntheorem "),
        "errors": errs[:5],
        "sha256": hashlib.sha256(text.encode()).hexdigest(),
    }


def main(research_json: str | None, rda: str | None):
    t0 = time.time()
    docs = [
        yaml.safe_load((ROOT / f"localguide/ontology/{f}").read_text()) for f in ("rules.yaml", "rules_myeloma.yaml")
    ]
    rb = RuleBase.from_files(*docs)
    labels = {m["id"]: m["label"] for m in PACK["measures"]}
    meta = {r.id: {"layer": r.layer, "src": rb.meta.get(r.id, {}).get("src", "")} for r in rb.rules}
    claims = yaml.safe_load((ROOT / "localguide/packs/claims/myeloma.yaml").read_text())
    cohort = generate()
    tmp = Path(tempfile.mkdtemp())
    out_pat = []
    for p in cohort["patients"]:
        snaps = []
        for d in p["dates"]:
            s = snapshot(p, d, rb, labels, trace=False)
            facts = {c["fact"] for c in s["conclusions"]}
            lv = latest_values(p, d)
            ev = [
                match(e, facts, lv, p, d)
                for e in PACK["evidence"]
                if set(e.get("cards", [])) & {c["id"] for c in s["cards"]}
            ]
            base, _ = facts_from_records(p["observations"], p["events"], [], d)
            tr = next((f for f in base if f[0] == "mm_track" and f[1] == "mspike"), None)
            snaps.append(
                {
                    "asof": d,
                    "head": s["head"],
                    "n": s["proofs_checked"],
                    "track": dict(
                        zip(("baseline", "nadir", "reduction_pct", "rise_pct", "rise"), (v / 1000 for v in tr[2:]))
                    )
                    if tr
                    else None,
                    "cards": [
                        {k: c.get(k) for k in ("id", "title", "verdict", "because", "evidence", "fact", "hash")}
                        for c in s["cards"]
                        if not c["id"].startswith("missing_egfr")
                    ],
                    "facts": [
                        {
                            "fact": c["fact"],
                            "rule": c["rule"],
                            "layer": c["layer"],
                            "explain": c["explain"],
                            "evidence": c["evidence"],
                            "src": meta[c["rule"]]["src"],
                        }
                        for c in s["conclusions"]
                        if c["pred"] in KEEP or c["pred"] == "flag"
                    ],
                    "evidence": ev,
                }
            )
        full = snapshot(p, p["dates"][-1], rb, labels, lean=True, trace=False)
        out_pat.append(
            {k: p[k] for k in ("id", "name", "age", "sex", "course", "observations", "events", "reports")}
            | {"snapshots": snaps, "lean_text_len": len(full["lean"])}
        )
        p["_lean"] = full["lean"]
    # Lean: one file per person (derivations + partitions), and the tampered check
    lean = {}
    for p in cohort["patients"]:
        lean[p["id"]] = lean_check(p["_lean"], tmp, f"mm_{p['id']}")
    # tamper: claim the response is plain CR in a theorem statement while keeping the CR_MRDneg derivation
    src_l = cohort["patients"][2]["_lean"].splitlines()
    k = next(
        i for i, x in enumerate(src_l) if x.startswith("theorem concl_") and '"mm_resp_2016" [(Val.s "CR_MRDneg")]' in x
    )
    src_l[k] = src_l[k].replace('(Val.s "CR_MRDneg")', '(Val.s "CR")')
    bad = "\n".join(src_l)
    assert bad != cohort["patients"][2]["_lean"]
    lean["tampered"] = lean_check(bad, tmp, "mm_tampered")
    parts = [check_partition(g) for g in partitions(rb)]
    mm_parts = [x for x in parts if str(x["key"][1] if x.get("kind") == "multi" else x["key"][0]).startswith("mm_")]
    val = None
    if rda and Path(rda).exists():
        import validate_mgus

        val = validate_mgus.main(rda)
    out = {
        "built": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()),
        "rules": {
            "total": len(rb.rules),
            "myeloma": sum(1 for r in rb.rules if r.layer >= 4),
            "version": rb.version,
            "sources": {k: v for k, v in _sources().items()},
        },
        "partitions": mm_parts,
        "lean": lean,
        "pack": {k: PACK[k] for k in ("measures", "reports", "regimens", "evidence", "consult", "red_flags")},
        "claims": claims,
        "validation": val,
        "patients": out_pat,
        "seconds": round(time.time() - t0, 1),
    }
    DATA.mkdir(parents=True, exist_ok=True)
    (DATA / "myeloma.json").write_text(json.dumps(out, separators=(",", ":"), default=str))
    if research_json and Path(research_json).exists():
        R = json.loads(Path(research_json).read_text())
        R.pop("author_cites", None)
        (DATA / "research.json").write_text(json.dumps(R, separators=(",", ":")))
    print(
        json.dumps(
            {
                "seconds": out["seconds"],
                "lean": {k: (v.get("ok"), v.get("seconds")) for k, v in lean.items()},
                "partitions_ok": all(x["exhaustive"] and x["exclusive"] for x in mm_parts),
                "bytes": (DATA / "myeloma.json").stat().st_size,
            }
        )
    )


def _sources() -> dict:
    src = (ROOT / "localguide/ontology/gen_myeloma.py").read_text()
    block = src.split("Sources (each rule's `src` names one):")[1].split("Simplifications")[0]
    out = {}
    for line in block.strip().splitlines():
        line = line.strip()
        if line:
            k, _, v = line.partition(" ")
            out[k] = v.strip()
    return out


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else None, sys.argv[2] if len(sys.argv) > 2 else None)
