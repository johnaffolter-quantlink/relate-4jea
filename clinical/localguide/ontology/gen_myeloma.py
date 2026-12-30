"""Generate rules_myeloma.yaml: plasma-cell disorder criteria as stratified rules with declared partitions.

Run `PYTHONPATH=. python3 localguide/ontology/gen_myeloma.py` to rewrite the YAML. It is run as a
script rather than with `-m` because this directory holds the ontology's data files and shares its
name with localguide/ontology.py; making it a package as well would shadow that module. The output is committed so a reviewer
can read every rule; this script exists because some groups (R2-ISS, the 2/20/20 and Mayo MGUS models)
are every combination of a few yes/no inputs, which is easier to check when written by one loop.

Sources (each rule's `src` names one):
  imwg2014   Rajkumar SV et al. Lancet Oncol 2014;15:e538-48. Diagnosis of MM, SMM, MGUS; CRAB and SLiM.
  imwg2020   Mateos MV et al. Blood Cancer J 2020;10:102. Smoldering 2/20/20 risk model.
  mayo2005   Rajkumar SV et al. Blood 2005;106:812-7. MGUS risk of progression (M-protein, isotype, FLC ratio).
  iss2005    Greipp PR et al. J Clin Oncol 2005;23:3412-20. International Staging System.
  riss2015   Palumbo A et al. J Clin Oncol 2015;33:2863-9. Revised ISS.
  r2iss2022  D'Agostino M et al. J Clin Oncol 2022;40:3406-18. Second revision (R2-ISS).
  ims2025    Avet-Loiseau H et al. J Clin Oncol 2025;43:2739-51. IMS-IMWG genomic high-risk definition.
  imwg2016   Kumar S et al. Lancet Oncol 2016;17:e328-46. Response and MRD criteria.
  imwg2026   IMWG response update presented 2026 (COMy, Paris); not yet published. Draft rules only.

Simplifications, stated so they are not mistaken for the criteria:
  * Hypercalcemia uses only the absolute 11 mg/dL cut, not the "1 mg/dL above the upper limit" arm.
  * Hemoglobin counts toward CRAB only when a reviewer has attributed it to the plasma-cell disorder.
    The 2 g/dL-below-normal arm is not used.
  * Response is read from the serum M-spike only when baseline is at least 1 g/dL. Light-chain-only
    disease (dFLC), urine response, stringent CR and the confirmation rule are not modelled here.
  * With no attribution on record, hemoglobin under 10 g/dL derives nothing, so the diagnosis is unavailable.
  * Diagnosis, staging and risk read dx(m, V): the value on or before the first treatment line started (the
    latest value when no line has started), so treatment does not rewrite the diagnosis.
  * Response is measured from the start of the current treatment line (baseline = last value before it).
  * Progression after reaching zero M-spike treats any rise of 0.5 g/dL or more as progression.
"""

from __future__ import annotations

import itertools
from pathlib import Path

import yaml

OUT = Path(__file__).parent / "rules_myeloma.yaml"


def R(id, head, body, guard=(), explain="", src=""):
    r = {"id": id, "head": head, "body": body}
    if guard:
        r["guard"] = list(guard)
    r["explain"] = explain
    if src:
        r["src"] = src
    return r


def lt(v):  # dx(m, ?V): the value at diagnosis (last on or before the first treatment line, else latest)
    return ["dx", v[0], "?" + v[1]]


def now(v):  # latest(m, ?V): the newest value, for response
    return ["latest", v[0], "?" + v[1]]


def build() -> dict:
    L4, L5, L6, L7, L8 = [], [], [], [], []
    multi = []

    # ---------------------------------------------------------------- layer 4: indicators
    L4 += [
        R(
            "mm_ca_y",
            ["mm_ca", 1],
            [lt(("calcium", "V"))],
            ["?V > 11"],
            "Calcium {V} mg/dL is over 11: hypercalcemia (the C of CRAB)",
            "imwg2014",
        ),
        R(
            "mm_ca_n",
            ["mm_ca", 0],
            [lt(("calcium", "V"))],
            ["?V <= 11"],
            "Calcium {V} mg/dL is 11 or less: no hypercalcemia by the absolute cut",
            "imwg2014",
        ),
        R(
            "mm_bone_y",
            ["mm_bone", 1],
            [lt(("lytic_lesions", "V"))],
            ["?V >= 1"],
            "{V} lytic lesion(s) on imaging: bone disease (the B of CRAB)",
            "imwg2014",
        ),
        R(
            "mm_bone_n",
            ["mm_bone", 0],
            [lt(("lytic_lesions", "V"))],
            ["?V < 1"],
            "No lytic lesion on imaging",
            "imwg2014",
        ),
        R(
            "mm_s60_y",
            ["mm_bmpc60", 1],
            [lt(("bmpc", "V"))],
            ["?V >= 60"],
            "Clonal marrow plasma cells {V}% are 60% or more (the S of SLiM)",
            "imwg2014",
        ),
        R(
            "mm_s60_n",
            ["mm_bmpc60", 0],
            [lt(("bmpc", "V"))],
            ["?V < 60"],
            "Clonal marrow plasma cells {V}% are under 60%",
            "imwg2014",
        ),
        R(
            "mm_mri_y",
            ["mm_mri", 1],
            [lt(("mri_focal", "V"))],
            ["?V > 1"],
            "{V} focal lesions on MRI: more than one (the M of SLiM)",
            "imwg2014",
        ),
        R(
            "mm_mri_n",
            ["mm_mri", 0],
            [lt(("mri_focal", "V"))],
            ["?V <= 1"],
            "{V} focal lesion(s) on MRI: not more than one",
            "imwg2014",
        ),
    ]
    # renal: creatinine over 2 mg/dL or creatinine clearance under 40 mL/min
    rb = [lt(("creatinine", "Cr")), lt(("crcl", "CL"))]
    L4 += [
        R(
            "mm_renal_cr",
            ["mm_renal", 1],
            rb,
            ["?Cr > 2"],
            "Creatinine {Cr} mg/dL is over 2: renal insufficiency (the R of CRAB)",
            "imwg2014",
        ),
        R(
            "mm_renal_cl",
            ["mm_renal", 1],
            rb,
            ["?Cr <= 2", "?CL < 40"],
            "Creatinine clearance {CL} mL/min is under 40: renal insufficiency (the R of CRAB)",
            "imwg2014",
        ),
        R(
            "mm_renal_n",
            ["mm_renal", 0],
            rb,
            ["?Cr <= 2", "?CL >= 40"],
            "Creatinine {Cr} mg/dL and clearance {CL} mL/min: no renal insufficiency by CRAB",
            "imwg2014",
        ),
    ]
    multi.append(
        {
            "name": "mm_renal",
            "rules": ["mm_renal_cr", "mm_renal_cl", "mm_renal_n"],
            "note": "CRAB renal arm over creatinine and creatinine clearance",
        }
    )
    # anemia: hemoglobin under 10 g/dL counts only when attributed to the plasma-cell disorder.
    # anemia_attr: 0 = attribution not yet made, 1 = attributed to the plasma-cell disorder, 2 = another cause.
    ab = [lt(("hgb", "H")), lt(("anemia_attr", "X"))]
    L4 += [
        R(
            "mm_anemia_n",
            ["mm_anemia", 0],
            [lt(("hgb", "H"))],
            ["?H >= 10"],
            "Hemoglobin {H} g/dL is 10 or more: no anemia by the CRAB cut",
            "imwg2014",
        ),
        R(
            "mm_anemia_y",
            ["mm_anemia", 1],
            ab,
            ["?H < 10", "?X >= 1", "?X < 2"],
            "Hemoglobin {H} g/dL is under 10 and a reviewer attributed it to the plasma-cell disorder (the A of CRAB)",
            "imwg2014",
        ),
        R(
            "mm_anemia_p",
            ["mm_anemia", 2],
            ab,
            ["?H < 10", "?X < 1"],
            "Hemoglobin {H} g/dL is under 10 but its cause has not been attributed yet; it cannot count as CRAB",
            "imwg2014",
        ),
        R(
            "mm_anemia_o",
            ["mm_anemia", 0],
            ab,
            ["?H < 10", "?X >= 2"],
            "Hemoglobin {H} g/dL is under 10 and a reviewer attributed it to another cause, so it is not CRAB",
            "imwg2014",
        ),
    ]
    multi.append(
        {
            "name": "mm_anemia",
            "rules": ["mm_anemia_n", "mm_anemia_y", "mm_anemia_p", "mm_anemia_o"],
            "domain": ["?X >= 0", "?X <= 2"],
            "note": "CRAB anemia arm: hemoglobin with attribution (0 pending, 1 plasma-cell, 2 other)",
        }
    )
    # involved/uninvolved free light chain ratio 100 or more, with involved FLC 100 mg/L or more
    fb = [lt(("flc_ratio", "F")), lt(("flc_involved", "Lv"))]
    L4 += [
        R(
            "mm_flc_y",
            ["mm_flc100", 1],
            fb,
            ["?F >= 100", "?Lv >= 100"],
            "Involved:uninvolved light-chain ratio {F} is 100 or more with involved light chain {Lv} mg/L (the Li of SLiM)",
            "imwg2014",
        ),
        R(
            "mm_flc_n",
            ["mm_flc100", 0],
            fb,
            ["?F < 100"],
            "Involved:uninvolved light-chain ratio {F} is under 100",
            "imwg2014",
        ),
        R(
            "mm_flc_lo",
            ["mm_flc100", 0],
            fb,
            ["?F >= 100", "?Lv < 100"],
            "Ratio {F} is 100 or more but involved light chain {Lv} mg/L is under 100, so SLiM is not met",
            "imwg2014",
        ),
    ]
    multi.append(
        {
            "name": "mm_flc100",
            "rules": ["mm_flc_y", "mm_flc_n", "mm_flc_lo"],
            "note": "SLiM light-chain arm over ratio and involved level",
        }
    )

    # translocation indicator for the IMS-IMWG definition: any of t(4;14), t(14;16), t(14;20)
    tb = [lt(("t_4_14", "T1")), lt(("t_14_16", "T2")), lt(("t_14_20", "T3"))]
    L4 += [
        R("mm_tr_a", ["mm_tr", 1], tb, ["?T1 >= 1"], "t(4;14) is present", "ims2025"),
        R("mm_tr_b", ["mm_tr", 1], tb, ["?T1 < 1", "?T2 >= 1"], "t(14;16) is present", "ims2025"),
        R("mm_tr_c", ["mm_tr", 1], tb, ["?T1 < 1", "?T2 < 1", "?T3 >= 1"], "t(14;20) is present", "ims2025"),
        R(
            "mm_tr_n",
            ["mm_tr", 0],
            tb,
            ["?T1 < 1", "?T2 < 1", "?T3 < 1"],
            "None of t(4;14), t(14;16), t(14;20) is present",
            "ims2025",
        ),
    ]
    multi.append(
        {
            "name": "mm_tr",
            "rules": ["mm_tr_a", "mm_tr_b", "mm_tr_c", "mm_tr_n"],
            "domain": ["?T1 >= 0", "?T2 >= 0", "?T3 >= 0"],
            "note": "Any high-risk IgH translocation",
        }
    )
    # R-ISS high-risk FISH: del(17p), t(4;14), t(14;16)
    hb = [lt(("del17p_ccf", "C")), lt(("t_4_14", "T1")), lt(("t_14_16", "T2"))]
    L4 += [
        R("mm_hf_a", ["mm_hrfish", 1], hb, ["?C >= 20"], "del(17p) in {C}% of plasma cells", "riss2015"),
        R("mm_hf_b", ["mm_hrfish", 1], hb, ["?C < 20", "?T1 >= 1"], "t(4;14) is present", "riss2015"),
        R("mm_hf_c", ["mm_hrfish", 1], hb, ["?C < 20", "?T1 < 1", "?T2 >= 1"], "t(14;16) is present", "riss2015"),
        R(
            "mm_hf_n",
            ["mm_hrfish", 0],
            hb,
            ["?C < 20", "?T1 < 1", "?T2 < 1"],
            "No R-ISS high-risk abnormality: del(17p) {C}%, no t(4;14), no t(14;16)",
            "riss2015",
        ),
    ]
    multi.append(
        {
            "name": "mm_hrfish",
            "rules": ["mm_hf_a", "mm_hf_b", "mm_hf_c", "mm_hf_n"],
            "domain": ["?C >= 0", "?C <= 100", "?T1 >= 0", "?T2 >= 0"],
            "note": "R-ISS high-risk FISH; del(17p) read at the 20% cancer-cell-fraction cut",
        }
    )
    # beta-2 microglobulin 5.5 mg/L or more with normal creatinine (IMS-IMWG arm)
    kb = [lt(("b2m", "B")), lt(("creatinine", "Cr"))]
    L4 += [
        R(
            "mm_bk_y",
            ["mm_b2m_hi", 1],
            kb,
            ["?B >= 5.5", "?Cr < 1.2"],
            "Beta-2 microglobulin {B} mg/L is 5.5 or more with creatinine {Cr} mg/dL under 1.2",
            "ims2025",
        ),
        R("mm_bk_lo", ["mm_b2m_hi", 0], kb, ["?B < 5.5"], "Beta-2 microglobulin {B} mg/L is under 5.5", "ims2025"),
        R(
            "mm_bk_cr",
            ["mm_b2m_hi", 0],
            kb,
            ["?B >= 5.5", "?Cr >= 1.2"],
            "Beta-2 microglobulin {B} mg/L is high but creatinine {Cr} mg/dL is 1.2 or more, so it may reflect the kidneys",
            "ims2025",
        ),
    ]
    multi.append(
        {"name": "mm_b2m_hi", "rules": ["mm_bk_y", "mm_bk_lo", "mm_bk_cr"], "note": "IMS-IMWG beta-2 microglobulin arm"}
    )
    # ISS
    ib = [lt(("b2m", "B")), lt(("albumin", "Al"))]
    L4 += [
        R(
            "mm_iss1",
            ["mm_iss", 1],
            ib,
            ["?B < 3.5", "?Al >= 3.5"],
            "Beta-2 microglobulin {B} mg/L under 3.5 and albumin {Al} g/dL 3.5 or more: ISS stage I",
            "iss2005",
        ),
        R(
            "mm_iss2a",
            ["mm_iss", 2],
            ib,
            ["?B < 3.5", "?Al < 3.5"],
            "Beta-2 microglobulin {B} mg/L under 3.5 with albumin {Al} g/dL under 3.5: ISS stage II",
            "iss2005",
        ),
        R(
            "mm_iss2b",
            ["mm_iss", 2],
            ib,
            ["?B >= 3.5", "?B < 5.5"],
            "Beta-2 microglobulin {B} mg/L is from 3.5 to under 5.5: ISS stage II",
            "iss2005",
        ),
        R(
            "mm_iss3",
            ["mm_iss", 3],
            ib,
            ["?B >= 5.5"],
            "Beta-2 microglobulin {B} mg/L is 5.5 or more: ISS stage III",
            "iss2005",
        ),
    ]
    multi.append({"name": "mm_iss", "rules": ["mm_iss1", "mm_iss2a", "mm_iss2b", "mm_iss3"], "note": "ISS"})
    # LDH above the report's upper limit (variable-vs-variable; outside the partition proofs)
    L4 += [
        R(
            "mm_ldh_y",
            ["mm_ldh_hi", 1],
            [["dx_ranged", "ldh", "?V", "?Lo", "?Hi"]],
            ["?V > ?Hi"],
            "LDH {V} U/L is above the report's upper limit {Hi}",
            "riss2015",
        ),
        R(
            "mm_ldh_n",
            ["mm_ldh_hi", 0],
            [["dx_ranged", "ldh", "?V", "?Lo", "?Hi"]],
            ["?V <= ?Hi"],
            "LDH {V} U/L is within the report's upper limit {Hi}",
            "riss2015",
        ),
    ]
    # progression check on the serum M-spike: rise of 25% or more from the lowest value, and an absolute
    # rise of 0.5 g/dL (1 g/dL when the lowest value was 5 g/dL or more)
    tk = [["mm_track", "mspike", "?B", "?N", "?Red", "?Q", "?A"]]
    L4 += [
        R(
            "mm_pd_y1",
            ["mm_pd", 1],
            tk,
            ["?Q >= 25", "?A >= 0.5", "?N < 5"],
            "M-spike rose {Q}% ({A} g/dL) from its lowest value {N} g/dL: progression by IMWG",
            "imwg2016",
        ),
        R(
            "mm_pd_y2",
            ["mm_pd", 1],
            tk,
            ["?Q >= 25", "?A >= 1", "?N >= 5"],
            "M-spike rose {Q}% ({A} g/dL) from a lowest value of {N} g/dL: progression by IMWG",
            "imwg2016",
        ),
        R("mm_pd_n1", ["mm_pd", 0], tk, ["?Q < 25"], "M-spike is up {Q}% from its lowest value, under 25%", "imwg2016"),
        R(
            "mm_pd_n2",
            ["mm_pd", 0],
            tk,
            ["?Q >= 25", "?A < 0.5"],
            "M-spike is up {Q}% but only {A} g/dL, under the 0.5 g/dL needed",
            "imwg2016",
        ),
        R(
            "mm_pd_n3",
            ["mm_pd", 0],
            tk,
            ["?Q >= 25", "?A >= 0.5", "?A < 1", "?N >= 5"],
            "M-spike is up {A} g/dL from {N} g/dL; 1 g/dL is needed when the lowest value was 5 or more",
            "imwg2016",
        ),
    ]
    multi.append(
        {
            "name": "mm_pd",
            "rules": ["mm_pd_y1", "mm_pd_y2", "mm_pd_n1", "mm_pd_n2", "mm_pd_n3"],
            "domain": ["?N >= 0", "?A >= 0", "?Q >= 0"],
            "note": "IMWG progressive disease on serum M-spike",
        }
    )

    # ---------------------------------------------------------------- layer 5: myeloma-defining events, response, staging
    mv = [
        ("mm_ca", "Ca"),
        ("mm_renal", "Rn"),
        ("mm_bone", "Bo"),
        ("mm_bmpc60", "S6"),
        ("mm_flc100", "Fl"),
        ("mm_mri", "Mr"),
    ]
    mb = [[p, "?" + v] for p, v in mv] + [["mm_anemia", "?An"]]
    names = {
        "Ca": "hypercalcemia",
        "Rn": "renal insufficiency",
        "Bo": "lytic bone disease",
        "S6": "60% or more marrow plasma cells",
        "Fl": "light-chain ratio 100 or more",
        "Mr": "more than one MRI focal lesion",
    }
    ids = []
    for k, (_, v) in enumerate(mv):
        g = [f"?{w} < 1" for _, w in mv[:k]] + [f"?{v} >= 1"]
        rid = f"mm_mde_{v.lower()}"
        ids.append(rid)
        L5.append(R(rid, ["mm_mde", 1], mb, g, f"A myeloma-defining event is present: {names[v]}", "imwg2014"))
    none = [f"?{w} < 1" for _, w in mv]
    L5 += [
        R(
            "mm_mde_an",
            ["mm_mde", 1],
            mb,
            none + ["?An >= 1", "?An < 2"],
            "A myeloma-defining event is present: anemia attributed to the plasma-cell disorder",
            "imwg2014",
        ),
        R(
            "mm_mde_pend",
            ["mm_mde", 2],
            mb,
            none + ["?An >= 2"],
            "No other myeloma-defining event; whether the anemia counts awaits attribution",
            "imwg2014",
        ),
        R("mm_mde_no", ["mm_mde", 0], mb, none + ["?An < 1"], "No myeloma-defining event (CRAB or SLiM)", "imwg2014"),
    ]
    ids += ["mm_mde_an", "mm_mde_pend", "mm_mde_no"]
    multi.append(
        {
            "name": "mm_mde",
            "rules": ids,
            "domain": [f"?{w} >= 0" for _, w in mv] + [f"?{w} <= 1" for _, w in mv] + ["?An >= 0", "?An <= 2"],
            "note": "Any CRAB or SLiM event, with anemia held back until attributed",
        }
    )

    # response, IMWG 2016 and the 2026 draft. Inputs: K progression (1/0), I immunofixation (0 neg, 1 pos),
    # P marrow plasma cells %, D MRD (0 not done, 1 positive, 2 negative at 1e-5, 3 negative at 1e-6), B baseline.
    rbody = [
        ["mm_line", "?Ln"],
        ["mm_pd", "?K"],
        ["mm_track", "mspike", "?B", "?N", "?Red", "?Q", "?A"],
        now(("ife", "I")),
        now(("bmpc", "P")),
        now(("mrd", "D")),
    ]
    base = ["?B >= 1", "?K < 1"]
    resp = {
        "2016": [
            ("pd", "PD", ["?B >= 1", "?K >= 1"], "progressive disease"),
            (
                "cr_mrd",
                "CR_MRDneg",
                base + ["?I < 1", "?P < 5", "?D >= 2"],
                "complete response, MRD-negative: immunofixation negative, marrow plasma cells {P}%, MRD negative",
            ),
            (
                "cr",
                "CR",
                base + ["?I < 1", "?P < 5", "?D < 2"],
                "complete response: immunofixation negative, marrow plasma cells {P}% (MRD not negative or not done)",
            ),
            (
                "vgpr_ife",
                "VGPR",
                base + ["?I < 1", "?P >= 5"],
                "very good partial response: immunofixation negative but marrow plasma cells {P}% are 5% or more",
            ),
            (
                "vgpr",
                "VGPR",
                base + ["?I >= 1", "?Red >= 90"],
                "very good partial response: M-spike down {Red}% from baseline {B} g/dL",
            ),
            (
                "pr",
                "PR",
                base + ["?I >= 1", "?Red >= 50", "?Red < 90"],
                "partial response: M-spike down {Red}% from baseline {B} g/dL",
            ),
            (
                "mr",
                "MR",
                base + ["?I >= 1", "?Red >= 25", "?Red < 50"],
                "minimal response: M-spike down {Red}% from baseline {B} g/dL",
            ),
            ("sd", "SD", base + ["?I >= 1", "?Red < 25"], "stable disease: M-spike down {Red}%, under 25%"),
        ],
        "2026": [
            ("pd", "PD", ["?B >= 1", "?K >= 1"], "progressive disease"),
            (
                "cr_mrd",
                "CR_MRDneg",
                base + ["?I < 1", "?P < 5", "?D >= 2"],
                "complete response, MRD-negative (the draft also names a deeper stringent MRD state)",
            ),
            ("cr", "CR", base + ["?I < 1", "?P < 5", "?D < 2"], "complete response (MRD not negative or not done)"),
            (
                "vgpr_ife",
                "VGPR",
                base + ["?I < 1", "?P >= 5"],
                "very good partial response: immunofixation negative, marrow plasma cells {P}%",
            ),
            ("vgpr", "VGPR", base + ["?I >= 1", "?Red >= 90"], "very good partial response: M-spike down {Red}%"),
            ("pr", "PR", base + ["?I >= 1", "?Red >= 50", "?Red < 90"], "partial response: M-spike down {Red}%"),
            (
                "sd",
                "SD",
                base + ["?I >= 1", "?Red < 50"],
                "stable disease: M-spike down {Red}%; the draft removes minimal response and says stable disease is not a response",
            ),
        ],
    }
    for ver, rows in resp.items():
        rid = []
        for key, val, g, ex in rows:
            i = f"mm_r{ver[2:]}_{key}"
            rid.append(i)
            L5.append(
                R(
                    i,
                    [f"mm_resp_{ver}", val],
                    rbody,
                    ["?Ln >= 1", *g],
                    f"IMWG {ver}{' draft' if ver == '2026' else ''}: {ex}",
                    f"imwg{ver}",
                )
            )
        multi.append(
            {
                "name": f"mm_resp_{ver}",
                "rules": rid,
                "domain": [
                    "?Ln >= 1",
                    "?B >= 1",
                    "?K >= 0",
                    "?K <= 1",
                    "?I >= 0",
                    "?I <= 1",
                    "?P >= 0",
                    "?P <= 100",
                    "?D >= 0",
                    "?D <= 3",
                    "?Red <= 100",
                ],
                "note": f"IMWG {ver} response categories on a measurable serum M-spike"
                + (" (draft, not yet published)" if ver == "2026" else ""),
            }
        )

    # R-ISS over ISS stage S, high-risk FISH H, LDH high Ld
    rsb = [["mm_iss", "?S"], ["mm_hrfish", "?H"], ["mm_ldh_hi", "?Ld"]]
    rs = [
        ("1", 1, ["?S < 2", "?H < 1", "?Ld < 1"], "ISS I with standard-risk FISH and normal LDH: R-ISS I"),
        ("3a", 3, ["?S >= 3", "?H >= 1"], "ISS III with high-risk FISH: R-ISS III"),
        ("3b", 3, ["?S >= 3", "?H < 1", "?Ld >= 1"], "ISS III with high LDH: R-ISS III"),
        ("2a", 2, ["?S < 2", "?H >= 1"], "ISS I with high-risk FISH: R-ISS II"),
        ("2b", 2, ["?S < 2", "?H < 1", "?Ld >= 1"], "ISS I with high LDH: R-ISS II"),
        ("2c", 2, ["?S >= 2", "?S < 3"], "ISS II: R-ISS II"),
        ("2d", 2, ["?S >= 3", "?H < 1", "?Ld < 1"], "ISS III without high-risk FISH or high LDH: R-ISS II"),
    ]
    for k, v, g, ex in rs:
        L5.append(R(f"mm_riss{k}", ["mm_riss", v], rsb, g, ex, "riss2015"))
    multi.append(
        {
            "name": "mm_riss",
            "rules": [f"mm_riss{k}" for k, *_ in rs],
            "domain": ["?S >= 1", "?S <= 3", "?H >= 0", "?H <= 1", "?Ld >= 0", "?Ld <= 1"],
            "note": "R-ISS",
        }
    )

    # R2-ISS: ISS II 1, ISS III 1.5, del(17p) 1, high LDH 1, t(4;14) 1, 1q gain 0.5. Every combination.
    r2b = [["mm_iss", "?S"], lt(("del17p_ccf", "C")), ["mm_ldh_hi", "?Ld"], lt(("t_4_14", "T1")), lt(("gain_1q", "G1"))]
    r2ids = []
    for s, d, ldh, t, q in itertools.product((1, 2, 3), (0, 1), (0, 1), (0, 1), (0, 1)):
        pts = {1: 0, 2: 1, 3: 1.5}[s] + d + ldh + t + 0.5 * q
        grp = 1 if pts == 0 else 2 if pts <= 1 else 3 if pts <= 2.5 else 4
        g = [{1: "?S < 2", 2: "?S >= 2", 3: "?S >= 3"}[s]] + (["?S < 3"] if s == 2 else [])
        g += [
            "?C >= 20" if d else "?C < 20",
            "?Ld >= 1" if ldh else "?Ld < 1",
            "?T1 >= 1" if t else "?T1 < 1",
            "?G1 >= 3" if q else "?G1 < 3",
        ]
        rid = f"mm_r2_{s}{d}{ldh}{t}{q}"
        r2ids.append(rid)
        parts = [f"ISS {['I', 'II', 'III'][s - 1]}"] + [
            n for n, on in (("del(17p)", d), ("high LDH", ldh), ("t(4;14)", t), ("1q gain", q)) if on
        ]
        L5.append(
            R(
                rid,
                ["mm_r2iss", grp],
                r2b,
                g,
                f"{' + '.join(parts)} scores {pts:g} points: R2-ISS {['I', 'II', 'III', 'IV'][grp - 1]}",
                "r2iss2022",
            )
        )
    multi.append(
        {
            "name": "mm_r2iss",
            "rules": r2ids,
            "domain": ["?S >= 1", "?S <= 3", "?C >= 0", "?C <= 100", "?Ld >= 0", "?Ld <= 1", "?T1 >= 0", "?G1 >= 0"],
            "note": "R2-ISS: all 48 combinations of its five inputs (checked exactly; too many for pairwise Lean)",
        }
    )

    # IMS-IMWG 2025 genomic and clinical high risk
    hb = [
        lt(("del17p_ccf", "C")),
        lt(("tp53_mut", "Tp")),
        ["mm_tr", "?Tr"],
        lt(("gain_1q", "G1")),
        lt(("del_1p32", "P1")),
        ["mm_b2m_hi", "?Bk"],
    ]
    hr = [
        ("17p", "high", ["?C >= 20"], "del(17p) in {C}% of plasma cells, 20% or more"),
        ("tp53", "high", ["?C < 20", "?Tp >= 1"], "TP53 mutation"),
        ("b2m", "high", ["?C < 20", "?Tp < 1", "?Bk >= 1"], "beta-2 microglobulin 5.5 or more with normal creatinine"),
        ("bi1p", "high", ["?C < 20", "?Tp < 1", "?Bk < 1", "?P1 >= 2"], "biallelic del(1p32)"),
        (
            "1p1q",
            "high",
            ["?C < 20", "?Tp < 1", "?Bk < 1", "?P1 >= 1", "?P1 < 2", "?G1 >= 3"],
            "monoallelic del(1p32) with 1q gain or amplification",
        ),
        (
            "tr1p",
            "high",
            ["?C < 20", "?Tp < 1", "?Bk < 1", "?P1 >= 1", "?P1 < 2", "?G1 < 3", "?Tr >= 1"],
            "high-risk translocation with del(1p32)",
        ),
        (
            "tr1q",
            "high",
            ["?C < 20", "?Tp < 1", "?Bk < 1", "?P1 < 1", "?G1 >= 3", "?Tr >= 1"],
            "high-risk translocation with 1q gain or amplification",
        ),
        (
            "std_a",
            "standard",
            ["?C < 20", "?Tp < 1", "?Bk < 1", "?P1 >= 1", "?P1 < 2", "?G1 < 3", "?Tr < 1"],
            "monoallelic del(1p32) alone",
        ),
        (
            "std_b",
            "standard",
            ["?C < 20", "?Tp < 1", "?Bk < 1", "?P1 < 1", "?G1 >= 3", "?Tr < 1"],
            "1q gain without a high-risk translocation or del(1p32)",
        ),
        (
            "std_c",
            "standard",
            ["?C < 20", "?Tp < 1", "?Bk < 1", "?P1 < 1", "?G1 < 3"],
            "none of the high-risk features",
        ),
    ]
    for k, v, g, ex in hr:
        L5.append(
            R(
                f"mm_ims_{k}",
                ["mm_ims", v],
                hb,
                g,
                f"IMS-IMWG 2025: {ex}, so {'high' if v == 'high' else 'standard'} risk",
                "ims2025",
            )
        )
    multi.append(
        {
            "name": "mm_ims",
            "rules": [f"mm_ims_{k}" for k, *_ in hr],
            "domain": [
                "?C >= 0",
                "?C <= 100",
                "?Tp >= 0",
                "?Tp <= 1",
                "?Tr >= 0",
                "?Tr <= 1",
                "?G1 >= 0",
                "?P1 >= 0",
                "?P1 <= 2",
                "?Bk >= 0",
                "?Bk <= 1",
            ],
            "note": "IMS-IMWG 2025 high-risk myeloma",
        }
    )

    # ---------------------------------------------------------------- layer 6: diagnosis
    db = [["mm_mde", "?E"], lt(("bmpc", "P")), lt(("plasmacytoma", "Z")), lt(("mspike", "M"))]
    dx = [
        (
            "mm_bm",
            "MM",
            ["?E >= 1", "?E < 2", "?P >= 10"],
            "Marrow plasma cells {P}% are 10% or more and a myeloma-defining event is present: multiple myeloma",
        ),
        (
            "mm_pc",
            "MM",
            ["?E >= 1", "?E < 2", "?P < 10", "?Z >= 1"],
            "A biopsy-proven plasmacytoma with a myeloma-defining event: multiple myeloma",
        ),
        (
            "mde_only",
            "review",
            ["?E >= 1", "?E < 2", "?P < 10", "?Z < 1"],
            "A myeloma-defining event without 10% marrow plasma cells or a plasmacytoma: the clonal criterion is not met",
        ),
        ("pend", "pending", ["?E >= 2"], "The diagnosis waits on whether the anemia is from the plasma-cell disorder"),
        (
            "smm_bm",
            "SMM",
            ["?E < 1", "?P >= 10"],
            "Marrow plasma cells {P}% are 10% or more with no myeloma-defining event: smoldering myeloma",
        ),
        (
            "smm_m",
            "SMM",
            ["?E < 1", "?P < 10", "?M >= 3"],
            "M-spike {M} g/dL is 3 or more with no myeloma-defining event: smoldering myeloma",
        ),
        (
            "mgus",
            "MGUS",
            ["?E < 1", "?P < 10", "?M > 0", "?M < 3"],
            "M-spike {M} g/dL is under 3 and marrow plasma cells {P}% under 10%, no end-organ damage: MGUS",
        ),
        ("none", "none", ["?E < 1", "?P < 10", "?M <= 0"], "No serum M-spike and marrow plasma cells {P}% under 10%"),
    ]
    for k, v, g, ex in dx:
        L6.append(R(f"mm_dx_{k}", ["mm_dx", v], db, g, ex, "imwg2014"))
    multi.append(
        {
            "name": "mm_dx",
            "rules": [f"mm_dx_{k}" for k, *_ in dx],
            "domain": ["?E >= 0", "?E <= 2", "?P >= 0", "?P <= 100", "?Z >= 0", "?Z <= 1", "?M >= 0"],
            "note": "IMWG 2014: MM, smoldering myeloma or MGUS",
        }
    )

    # ---------------------------------------------------------------- layer 7: precursor risk models
    sb = [["mm_dx", "SMM"], lt(("mspike", "M")), lt(("flc_ratio", "F")), lt(("bmpc", "P"))]
    sids = []
    for m, f, p in itertools.product((0, 1), (0, 1), (0, 1)):
        n = m + f + p
        v = ["low", "intermediate", "high", "high"][n]
        g = ["?M > 2" if m else "?M <= 2", "?F > 20" if f else "?F <= 20", "?P > 20" if p else "?P <= 20"]
        rid = f"mm_smm_{m}{f}{p}"
        sids.append(rid)
        have = [
            x
            for x, on in (
                ("M-spike over 2 g/dL", m),
                ("light-chain ratio over 20", f),
                ("marrow plasma cells over 20%", p),
            )
            if on
        ]
        L7.append(
            R(
                rid,
                ["mm_smm_risk", v],
                sb,
                g,
                f"2/20/20: {n} of 3 factors ({', '.join(have) or 'none'}): {v} risk",
                "imwg2020",
            )
        )
    multi.append(
        {
            "name": "mm_smm_risk",
            "rules": sids,
            "domain": ["?M >= 0", "?F >= 0", "?P >= 0"],
            "note": "IMWG 2/20/20 smoldering risk; 2-year progression 6%, 18%, 44% in the derivation",
        }
    )

    gb = [["mm_dx", "MGUS"], lt(("mspike", "M")), lt(("igg_isotype", "Ig")), lt(("flc_kl", "R"))]
    gids = []
    for m, ig, f in itertools.product((0, 1), (0, 1), ("lo", "n", "hi")):
        n = m + (1 - ig) + (f != "n")
        v = ["low", "low_intermediate", "high_intermediate", "high"][n]
        g = ["?M >= 1.5" if m else "?M < 1.5", "?Ig >= 1" if ig else "?Ig < 1"]
        g += {"lo": ["?R < 0.26"], "n": ["?R >= 0.26", "?R <= 1.65"], "hi": ["?R > 1.65"]}[f]
        rid = f"mm_mgus_{m}{ig}{f}"
        gids.append(rid)
        have = [
            x
            for x, on in (
                ("M-spike 1.5 g/dL or more", m),
                ("non-IgG isotype", 1 - ig),
                ("abnormal kappa:lambda ratio", f != "n"),
            )
            if on
        ]
        L7.append(
            R(
                rid,
                ["mm_mgus_risk", v],
                gb,
                g,
                f"Mayo MGUS model: {n} of 3 factors ({', '.join(have) or 'none'}): {v.replace('_', '-')} risk",
                "mayo2005",
            )
        )
    multi.append(
        {
            "name": "mm_mgus_risk",
            "rules": gids,
            "domain": ["?M >= 0", "?Ig >= 0", "?Ig <= 1", "?R >= 0"],
            "note": "Mayo MGUS risk; 20-year progression 5% (low) to 58% (high) in the derivation",
        }
    )

    # ---------------------------------------------------------------- layer 6b: sufficient conditions
    # These fire on part of the record, before every input is present. Each is a condition that settles the
    # diagnosis on its own under IMWG 2014, so a reviewer (or a test-ordering policy) can stop early. They are
    # NOT a partition: they say when the answer is already fixed, never when it is not, and every one of them
    # concludes MM. test_myeloma.py checks soundness over random records: whenever one fires on a subset, the
    # full rules on the complete record must agree. That check removed an earlier rule which read "no M-protein
    # and under 10% plasma cells means no disorder": a plasmacytoma or light-chain disease makes it false.
    L6 += [
        R(
            "mm_early_s60",
            ["mm_dx_early", "MM"],
            [lt(("bmpc", "P"))],
            ["?P >= 60"],
            "Clonal marrow plasma cells {P}% are 60% or more: a myeloma-defining event on its own, and above the "
            "10% clonal threshold, so this is multiple myeloma whatever the rest of the record shows",
            "imwg2014",
        ),
        R(
            "mm_early_bone",
            ["mm_dx_early", "MM"],
            [lt(("bmpc", "P")), lt(("lytic_lesions", "B"))],
            ["?P >= 10", "?B >= 1"],
            "Marrow plasma cells {P}% with {B} lytic lesion(s): clonal plus a CRAB event, so multiple myeloma",
            "imwg2014",
        ),
        R(
            "mm_early_ca",
            ["mm_dx_early", "MM"],
            [lt(("bmpc", "P")), lt(("calcium", "C"))],
            ["?P >= 10", "?C > 11"],
            "Marrow plasma cells {P}% with calcium {C} mg/dL: clonal plus hypercalcemia, so multiple myeloma",
            "imwg2014",
        ),
        R(
            "mm_early_renal",
            ["mm_dx_early", "MM"],
            [lt(("bmpc", "P")), lt(("creatinine", "Cr"))],
            ["?P >= 10", "?Cr > 2"],
            "Marrow plasma cells {P}% with creatinine {Cr} mg/dL: clonal plus renal insufficiency, so multiple myeloma",
            "imwg2014",
        ),
        R(
            "mm_early_flc",
            ["mm_dx_early", "MM"],
            [lt(("bmpc", "P")), lt(("flc_ratio", "F")), lt(("flc_involved", "Lv"))],
            ["?P >= 10", "?F >= 100", "?Lv >= 100"],
            "Marrow plasma cells {P}% with light-chain ratio {F} and involved light chain {Lv} mg/L: clonal plus a "
            "SLiM event, so multiple myeloma",
            "imwg2014",
        ),
        R(
            "mm_early_mri",
            ["mm_dx_early", "MM"],
            [lt(("bmpc", "P")), lt(("mri_focal", "M"))],
            ["?P >= 10", "?M > 1"],
            "Marrow plasma cells {P}% with {M} focal MRI lesions: clonal plus a SLiM event, so multiple myeloma",
            "imwg2014",
        ),
    ]

    # ---------------------------------------------------------------- layer 8: Decision Cards
    def flag(name, body, ex, src="", guard=()):
        L8.append(R(f"flag_{name}", ["flag", name], body, guard, ex, src))

    flag(
        "mm_dx_early",
        [["mm_dx_early", "MM"]],
        "Meets criteria for multiple myeloma on part of the record; the remaining tests cannot change it",
        "imwg2014",
    )
    flag("mm_dx_mm", [["mm_dx", "MM"]], "Meets IMWG criteria for multiple myeloma", "imwg2014")
    flag("mm_dx_smm", [["mm_dx", "SMM"]], "Meets IMWG criteria for smoldering myeloma", "imwg2014")
    flag("mm_dx_mgus", [["mm_dx", "MGUS"]], "Meets IMWG criteria for MGUS", "imwg2014")
    flag("mm_dx_pending", [["mm_dx", "pending"]], "Diagnosis waits on anemia attribution", "imwg2014")
    flag("mm_dx_review", [["mm_dx", "review"]], "Myeloma-defining event without the clonal criterion", "imwg2014")
    flag("mm_smm_high", [["mm_smm_risk", "high"]], "High-risk smoldering myeloma by 2/20/20", "imwg2020")
    flag("mm_mgus_high", [["mm_mgus_risk", "high"]], "High-risk MGUS by the Mayo model", "mayo2005")
    flag("mm_ims_high", [["mm_dx", "MM"], ["mm_ims", "high"]], "High-risk myeloma by IMS-IMWG 2025", "ims2025")
    flag("mm_riss3", [["mm_dx", "MM"], ["mm_riss", 3]], "R-ISS stage III", "riss2015")
    flag("mm_r2iss4", [["mm_dx", "MM"], ["mm_r2iss", 4]], "R2-ISS group IV", "r2iss2022")
    flag("mm_progression", [["mm_resp_2016", "PD"]], "Progressive disease on the serum M-spike", "imwg2016")
    flag("mm_mrd_neg", [["mm_resp_2016", "CR_MRDneg"]], "Complete response with negative MRD", "imwg2016")
    flag(
        "mm_criteria_diff",
        [["mm_resp_2016", "MR"], ["mm_resp_2026", "SD"]],
        "Minimal response under IMWG 2016 becomes stable disease under the 2026 draft",
        "imwg2026",
    )
    flag(
        "mm_anemia_attr",
        [["mm_anemia", 2]],
        "Anemia present; attribution to the plasma-cell disorder not yet made",
        "imwg2014",
    )
    flag(
        "mm_not_measurable",
        [["mm_line", "?Ln"], ["mm_track", "mspike", "?B", "?N", "?Red", "?Q", "?A"]],
        "Baseline M-spike {B} g/dL is under 1: response cannot be read from the serum M-spike",
        "imwg2016",
        ["?B < 1"],
    )

    return {
        "version": "0.1.0",
        "functional": [
            "mm_ca",
            "mm_renal",
            "mm_anemia",
            "mm_bone",
            "mm_bmpc60",
            "mm_flc100",
            "mm_mri",
            "mm_tr",
            "mm_hrfish",
            "mm_b2m_hi",
            "mm_iss",
            "mm_ldh_hi",
            "mm_pd",
            "mm_mde",
            "mm_resp_2016",
            "mm_resp_2026",
            "mm_riss",
            "mm_r2iss",
            "mm_ims",
            "mm_dx",
            "mm_smm_risk",
            "mm_mgus_risk",
        ],
        "layers": {
            4: {"name": "myeloma indicators", "rules": L4},
            5: {"name": "myeloma events, response and staging", "rules": L5},
            6: {"name": "myeloma diagnosis", "rules": L6},
            7: {"name": "precursor risk", "rules": L7},
            8: {"name": "myeloma decision cards", "rules": L8},
        },
        "multi_partitions": multi,
        "flags": {
            "mm_dx_pending": {
                "title": "Anemia attribution needed before a diagnosis",
                "verdict": "review",
                "order": 30,
            },
            "mm_anemia_attr": {"title": "Anemia: cause not yet attributed", "verdict": "review", "order": 31},
            "mm_progression": {"title": "Myeloma progression (IMWG)", "verdict": "review", "order": 32},
            "mm_dx_review": {
                "title": "Myeloma-defining event without clonal criterion",
                "verdict": "review",
                "order": 33,
            },
            "mm_ims_high": {"title": "High-risk myeloma (IMS-IMWG 2025)", "verdict": "review", "order": 34},
            "mm_r2iss4": {"title": "R2-ISS group IV", "verdict": "review", "order": 35},
            "mm_riss3": {"title": "R-ISS stage III", "verdict": "review", "order": 36},
            "mm_dx_mm": {"title": "Meets criteria for multiple myeloma", "verdict": "review", "order": 37},
            "mm_dx_early": {
                "title": "Diagnosis already settled by part of the record",
                "verdict": "review",
                "order": 29,
            },
            "mm_smm_high": {"title": "High-risk smoldering myeloma (2/20/20)", "verdict": "review", "order": 38},
            "mm_dx_smm": {"title": "Meets criteria for smoldering myeloma", "verdict": "review", "order": 39},
            "mm_mgus_high": {"title": "High-risk MGUS (Mayo model)", "verdict": "review", "order": 40},
            "mm_dx_mgus": {"title": "Meets criteria for MGUS", "verdict": "review", "order": 41},
            "mm_criteria_diff": {
                "title": "Response differs between IMWG 2016 and the 2026 draft",
                "verdict": "review",
                "order": 42,
            },
            "mm_not_measurable": {
                "title": "Response not measurable by serum M-spike",
                "verdict": "review",
                "order": 43,
            },
            "mm_mrd_neg": {"title": "Complete response, MRD-negative", "verdict": "decided", "order": 44},
        },
    }


HEADER = """# GENERATED by localguide/ontology/gen_myeloma.py; edit that file, then regenerate.
# Plasma-cell disorder rules: IMWG 2014 diagnosis, 2/20/20 and Mayo MGUS risk, ISS, R-ISS, R2-ISS,
# IMS-IMWG 2025 high risk, IMWG 2016 response and the 2026 draft. Sources and simplifications are listed in
# the generator's docstring. Not clinically reviewed; not medical advice.
"""


def main():
    OUT.write_text(HEADER + yaml.safe_dump(build(), sort_keys=False, width=140))
    print(OUT)


if __name__ == "__main__":
    main()
