"""Turn the harvested record into a research graph and the analyses the explorer shows.

  who           investigators ranked by citations within the myeloma set, their institutions, co-authors
  cites         author-to-author and group-to-group citation flows inside the set
  schools       institutions and countries; co-authorship communities (label propagation, deterministic)
  sponsors      who sponsors registered phase 2/3 studies, by sponsor class and era; industry-academic links
  eligibility   which comorbidities registered trials exclude, and at what thresholds: the people a trial
                result may not describe
  topics        how often each comorbidity or influencing factor is studied together with another

Every row carries the ids it was computed from (OpenAlex W/A/I ids, NCT ids) so a reader can open the source.
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path

from ..stable import top as most_common

DISEASE = re.compile(r"myeloma|gammopath|plasma.?cell|amyloidosis|plasmacytoma|waldenstr", re.IGNORECASE)

# Comorbidity and eligibility patterns over trial eligibility text. Each: id, label, regex, optional threshold
# extractor. Matched in the exclusion section when one can be found, else in the whole text.
EXCL = [
    (
        "renal",
        "Kidney function limit (creatinine clearance or eGFR)",
        r"(creatinine clearance|crcl|egfr|glomerular filtration)[^.\n]{0,60}?(<|less than|≤|<=|below|≥|>=|>|greater than|at least|of)\s*(\d{2})",
        3,
    ),
    ("dialysis", "Dialysis", r"dialysis", None),
    (
        "ecog",
        "Performance status limit (ECOG, highest score allowed)",
        r"(?:ecog|eastern cooperative oncology group)[^\n]{0,45}?((?:[0-4]\s*(?:,|-|–|to|or|and|≤|<=|\\<=|\\<)?\s*){1,5})",
        "maxdigit",
    ),
    (
        "cardiac",
        "Heart disease (NYHA, LVEF, recent MI, QTc)",
        r"nyha|ejection fraction|lvef|myocardial infarction|qtc",
        None,
    ),
    ("neuropathy", "Peripheral neuropathy grade", r"neuropathy", None),
    (
        "prior_cancer",
        "Another cancer in recent years",
        r"(prior|previous|other|second|concurrent)\s+(active\s+)?malignanc",
        None,
    ),
    ("amyloid", "AL amyloidosis", r"amyloidosis", None),
    ("pcl", "Plasma cell leukemia", r"plasma cell leuk", None),
    ("cns", "Myeloma in the brain or spinal fluid (CNS)", r"\bcns\b|central nervous system|meningeal", None),
    ("hiv", "HIV", r"\bhiv\b|human immunodeficiency", None),
    ("hepatitis", "Hepatitis B or C", r"hepatitis\s*[bc]|\bhbv\b|\bhcv\b", None),
    ("liver", "Liver function limit (bilirubin, ALT/AST)", r"bilirubin|\balt\b|\bast\b|transaminase", None),
    ("lung", "Lung disease (COPD, FEV1, DLCO)", r"\bcopd\b|fev1|dlco|chronic obstructive", None),
    ("autoimmune", "Autoimmune disease", r"autoimmune", None),
    ("infection", "Active or uncontrolled infection", r"(active|uncontrolled|ongoing)\s+(systemic\s+)?infection", None),
    ("diabetes", "Uncontrolled diabetes", r"(uncontrolled|poorly controlled)\s+diabetes", None),
    ("pregnancy", "Pregnancy or breastfeeding", r"pregnan|breast.?feeding|lactating", None),
    ("cytopenia", "Blood count limits (neutrophils, platelets)", r"neutrophil|platelet", None),
    ("age_cap", "Upper age limit", None, None),
]


def norm_name(s: str) -> str:
    s = re.sub(
        r",?\s*(MD|M\.D\.|PhD|Ph\.D\.|MBBS|FRCP\w*|DO|MS|MSc|MPH|FACP|Prof\.?|Professor|Dr\.?)\b\.?", "", s or ""
    )
    return re.sub(r"\s+", " ", s).strip(" ,")


def exclusion_text(t: str) -> str:
    m = re.search(r"exclusion criteria", t, re.IGNORECASE)
    return t[m.end() :] if m else t


def analyze(raw: Path) -> dict:
    W = json.loads((raw / "works.json").read_text())
    T = json.loads((raw / "trials.json").read_text())
    works = [w for w in W["works"] if w.get("title") and DISEASE.search(w["title"]) and not w.get("is_retracted")]
    ctx = len(W["works"]) - len(works)
    ids = {w["id"] for w in works}
    topic_of = W["topic_of"]
    group_of = {k: v[0] for k, v in W["topics"].items()}

    # ---- authors, institutions, co-authorship
    A: dict[str, dict] = {}
    inst: dict[str, dict] = {}
    co = Counter()
    by_author_works = defaultdict(list)
    for w in works:
        auths = []
        for a in w["authorships"][:50]:
            aid = (a.get("author") or {}).get("id")
            if not aid:
                continue
            auths.append(aid)
            r = A.setdefault(
                aid,
                {
                    "id": aid,
                    "name": a["author"]["display_name"],
                    "orcid": a["author"].get("orcid"),
                    "works": 0,
                    "cites": 0,
                    "first": 0,
                    "last": 0,
                    "inst": Counter(),
                    "topics": Counter(),
                    "years": [],
                },
            )
            r["works"] += 1
            r["cites"] += w["cited_by_count"]
            r["first"] += a["author_position"] == "first"
            r["last"] += a["author_position"] == "last"
            r["years"].append(w["publication_year"])
            for t in topic_of.get(w["id"], []):
                r["topics"][t] += 1
            for i in a.get("institutions", []):
                r["inst"][i["display_name"]] += 1
                x = inst.setdefault(
                    i["id"],
                    {
                        "id": i["id"],
                        "name": i["display_name"],
                        "country": i.get("country_code"),
                        "type": i.get("type"),
                        "works": set(),
                        "cites": 0,
                    },
                )
                if w["id"] not in x["works"]:
                    x["works"].add(w["id"])
                    x["cites"] += w["cited_by_count"]
            by_author_works[aid].append(w["id"])
        for x, y in combinations(sorted(set(auths))[:40], 2):
            co[(x, y)] += 1

    top = sorted(A.values(), key=lambda r: (-r["cites"], r["name"]))[:120]
    top_ids = {r["id"] for r in top}

    # communities among top authors: greedy modularity on co-authorship weights (deterministic)
    import networkx as nx

    nbr = defaultdict(Counter)
    G = nx.Graph()
    G.add_nodes_from(sorted(top_ids))
    for (x, y), k in sorted(co.items()):
        if x in top_ids and y in top_ids:
            nbr[x][y] += k
            nbr[y][x] += k
            G.add_edge(x, y, weight=k)
    label = {}
    for i, c in enumerate(nx.algorithms.community.greedy_modularity_communities(G, weight="weight", resolution=1.3)):
        for a in c:
            label[a] = i
    comm = defaultdict(list)
    for a in top_ids:
        comm[label[a]].append(a)
    communities = []
    for members in sorted(comm.values(), key=lambda m: -sum(A[x]["cites"] for x in m)):
        if len(members) < 2:
            continue
        insts = Counter()
        for x in members:
            insts.update(dict(most_common(A[x]["inst"], 2)))
        communities.append(
            {
                "members": sorted(members, key=lambda x: -A[x]["cites"]),
                "names": [A[x]["name"] for x in sorted(members, key=lambda x: -A[x]["cites"])][:12],
                # most_common breaks ties in insertion order, which is not stable between runs; name is
                "institutions": [n for n, _ in sorted(insts.items(), key=lambda kv: (-kv[1], kv[0]))[:6]],
                "cites": sum(A[x]["cites"] for x in members),
            }
        )

    # ---- citations inside the set: author -> author (top authors only), work -> work counts
    w_auth = {
        w["id"]: [a["author"]["id"] for a in w["authorships"][:50] if (a.get("author") or {}).get("id")] for w in works
    }
    cites_edges = Counter()
    internal = Counter()
    for w in works:
        for r in w.get("referenced_works", []):
            if r in ids:
                internal[r] += 1
                for x in w_auth[w["id"]]:
                    if x not in top_ids:
                        continue
                    for y in w_auth[r]:
                        if y in top_ids and y != x:
                            cites_edges[(x, y)] += 1
    comm_of = {a: i for i, c in enumerate(communities) for a in c["members"]}
    flow = Counter()
    for (x, y), k in cites_edges.items():
        if x in comm_of and y in comm_of:
            flow[(comm_of[x], comm_of[y])] += k

    # ---- funders declared on works
    fund = Counter()
    fund_w = defaultdict(list)
    for w in works:
        for f in w.get("funders") or []:
            n = f.get("display_name")
            if n:
                fund[n] += 1
                fund_w[n].append(w["id"])

    # ---- topics: co-study matrix
    topic_n = Counter()
    pair = Counter()
    for w in works:
        ts = sorted(set(topic_of.get(w["id"], [])))
        topic_n.update(ts)
        for x, y in combinations(ts, 2):
            pair[(x, y)] += 1
    top_works = {}
    for t in W["topics"]:
        ws = sorted([w for w in works if t in topic_of.get(w["id"], [])], key=lambda w: -w["cited_by_count"])[:8]
        top_works[t] = [
            {
                "id": w["id"],
                "title": w["title"],
                "year": w["publication_year"],
                "cites": w["cited_by_count"],
                "internal_cites": internal[w["id"]],
                "journal": ((w.get("primary_location") or {}).get("source") or {}).get("display_name"),
                "doi": w.get("doi"),
                "authors": [a["author"]["display_name"] for a in w["authorships"][:4]],
            }
            for w in ws
        ]

    # ---- trials
    trials, seen = [], set()
    for s in T:
        p = s["protocolSection"]
        if p["identificationModule"]["nctId"] in seen:
            continue
        seen.add(p["identificationModule"]["nctId"])
        conds = " ".join(p.get("conditionsModule", {}).get("conditions", []))
        if not DISEASE.search(conds):
            continue
        sp = p.get("sponsorCollaboratorsModule", {})
        el = p.get("eligibilityModule", {})
        des = p.get("designModule", {})
        trials.append(
            {
                "nct": p["identificationModule"]["nctId"],
                "title": p["identificationModule"].get("briefTitle"),
                "phase": "/".join(des.get("phases", [])),
                "status": p.get("statusModule", {}).get("overallStatus"),
                "start": (p.get("statusModule", {}).get("startDateStruct") or {}).get("date", ""),
                "n": (des.get("enrollmentInfo") or {}).get("count"),
                "masking": ((des.get("designInfo") or {}).get("maskingInfo") or {}).get("masking"),
                "allocation": (des.get("designInfo") or {}).get("allocation"),
                "lead": sp.get("leadSponsor", {}).get("name"),
                "lead_class": sp.get("leadSponsor", {}).get("class"),
                "collab": [(c.get("name"), c.get("class")) for c in sp.get("collaborators", [])],
                "officials": [
                    (norm_name(o.get("name")), o.get("affiliation"), o.get("role"))
                    for o in p.get("contactsLocationsModule", {}).get("overallOfficials", [])
                ],
                "countries": sorted(
                    {
                        loc.get("country")
                        for loc in p.get("contactsLocationsModule", {}).get("locations", [])
                        if loc.get("country")
                    }
                ),
                "elig": el.get("eligibilityCriteria", ""),
                "max_age": el.get("maximumAge"),
                "primary": [o.get("measure") for o in p.get("outcomesModule", {}).get("primaryOutcomes", [])][:3],
                "interventions": [
                    i.get("name", "") for i in p.get("armsInterventionsModule", {}).get("interventions", [])
                ],
                "has_results": s.get("hasResults"),
            }
        )

    def era(d):
        y = int(d[:4]) if d[:4].isdigit() else 0
        return "before 2010" if y < 2010 else "2010-2017" if y < 2018 else "2018-2026"

    spon = defaultdict(Counter)
    lead = Counter()
    pair_ia = Counter()
    officials = Counter()
    off_aff = defaultdict(Counter)
    off_trials = defaultdict(list)
    for t in trials:
        spon[(t["phase"], era(t["start"]))][t["lead_class"]] += 1
        lead[t["lead"]] += 1
        for c, cls in t["collab"]:
            if (t["lead_class"] == "INDUSTRY") != (cls == "INDUSTRY"):
                pair_ia[(t["lead"], c)] += 1
        for name, aff, role in t["officials"]:
            if name:
                officials[name] += 1
                off_aff[name][aff] += 1
                off_trials[name].append(t["nct"])

    # ---- eligibility mining (phase 3 interventional, myeloma)
    p3 = [t for t in trials if "PHASE3" in t["phase"]]
    elig = []
    for key, labelx, rx, grp in EXCL:
        if key == "age_cap":
            hit = [t for t in p3 if t["max_age"]]
            vals = Counter(t["max_age"] for t in hit)
        else:
            hit, vals = [], Counter()
            for t in p3:
                txt = t["elig"] if key in ("renal", "ecog", "liver", "cytopenia") else exclusion_text(t["elig"])
                m = re.search(rx, txt, re.IGNORECASE)
                if m:
                    hit.append(t)
                    if grp == "maxdigit":
                        ds = [int(x) for x in re.findall(r"[0-4]", m.group(1))]
                        if ds:
                            vals[str(max(ds))] += 1
                    elif grp:
                        vals[m.group(grp)] += 1
        elig.append(
            {
                "id": key,
                "label": labelx,
                "trials": len(hit),
                "share": round(len(hit) / max(1, len(p3)), 3),
                "thresholds": most_common(vals, 6),
                "examples": [t["nct"] for t in hit[:6]],
            }
        )

    within = sum(k for (a, b), k in flow.items() if a == b)
    total_flow = sum(flow.values()) or 1
    by_class = Counter(t["lead_class"] for t in p3)
    return {
        "within_group_citation_share": round(within / total_flow, 3),
        "phase3_lead_class": dict(by_class),
        "counts": {
            "works_myeloma": len(works),
            "works_context_excluded": ctx,
            "authors": len(A),
            "institutions": len(inst),
            "trials": len(trials),
            "phase3": len(p3),
            "funder_coverage": round(sum(1 for w in works if w.get("funders")) / max(1, len(works)), 3),
        },
        "authors": [
            {
                "id": r["id"],
                "name": r["name"],
                "orcid": r["orcid"],
                "works": r["works"],
                "cites": r["cites"],
                "first": r["first"],
                "last": r["last"],
                "span": [min(r["years"]), max(r["years"])],
                "institutions": [n for n, _ in most_common(r["inst"], 3)],
                "topics": [n for n, _ in most_common(r["topics"], 4)],
                "coauthors": [A[b]["name"] for b, _ in most_common(nbr[r["id"]], 6)],
                "community": comm_of.get(r["id"]),
            }
            for r in top
        ],
        "communities": [{k: v for k, v in c.items() if k != "members"} | {"ids": c["members"]} for c in communities],
        "citation_flow": [[a, b, k] for (a, b), k in sorted(flow.items(), key=lambda kv: -kv[1])[:60]],
        "author_cites": [[x, y, k] for (x, y), k in most_common(cites_edges, 200)],
        "institutions": sorted(
            (
                {
                    "id": x["id"],
                    "name": x["name"],
                    "country": x["country"],
                    "type": x["type"],
                    "works": len(x["works"]),
                    "cites": x["cites"],
                }
                for x in inst.values()
            ),
            key=lambda x: -x["cites"],
        )[:60],
        "funders": [{"name": n, "works": k, "examples": fund_w[n][:5]} for n, k in most_common(fund, 40)],
        "topics": {t: {"group": group_of[t], "works": topic_n[t], "top": top_works[t]} for t in W["topics"]},
        "topic_pairs": [[x, y, k] for (x, y), k in most_common(pair, 80)],
        "sponsors": {
            "by_phase_era": {f"{k[0]}|{k[1]}": dict(v) for k, v in sorted(spon.items())},
            "leads": most_common(lead, 40),
            "industry_academic": [[a, b, k] for (a, b), k in most_common(pair_ia, 40)],
        },
        "officials": [
            {
                "name": n,
                "trials": k,
                "affiliations": [a for a, _ in most_common(off_aff[n], 3)],
                "nct": off_trials[n][:12],
            }
            for n, k in most_common(officials, 80)
        ],
        "eligibility": elig,
        "therapies": therapies(trials),
        "hypotheses": hypotheses(trials, p3, flow),
        "citations": cite_graph(works, internal),
        "trials_index": [
            {
                k: t[k]
                for k in (
                    "nct",
                    "title",
                    "phase",
                    "status",
                    "start",
                    "n",
                    "lead",
                    "lead_class",
                    "masking",
                    "allocation",
                    "primary",
                    "has_results",
                    "countries",
                )
            }
            | {"collab": t["collab"], "officials": t["officials"][:4]}
            for t in p3
        ],
    }


CLASSES = [  # (class, target, pattern over intervention names and title)
    (
        "CAR-T",
        "BCMA",
        r"ciltacabtagene|cilta-cel|idecabtagene|ide-cel|anitocabtagene|zevorcabtagene|equecabtagene|bcma.{0,20}car|car.{0,20}bcma",
    ),
    ("CAR-T", "GPRC5D", r"gprc5d.{0,20}car|car.{0,20}gprc5d|arlocabtagene|mcarh109"),
    ("CAR-T", "other", r"\bcar[- ]?t\b|chimeric antigen receptor"),
    (
        "Bispecific",
        "BCMA",
        r"teclistamab|elranatamab|linvoseltamab|alnuctamab|abbv-383|etentamig|pacanalotamab|bcma.{0,20}(bispecific|cd3)",
    ),
    ("Bispecific", "GPRC5D", r"talquetamab|forimtamig|gprc5d.{0,20}(bispecific|cd3)"),
    ("Bispecific", "FcRH5", r"cevostamab|fcrh5"),
    ("Antibody-drug conjugate", "BCMA", r"belantamab"),
    ("Anti-CD38", "CD38", r"daratumumab|isatuximab|felzartamab"),
    ("CELMoD", "cereblon", r"iberdomide|mezigdomide"),
    (
        "Older backbone",
        "PI/IMiD/alkylator",
        r"bortezomib|carfilzomib|lenalidomide|thalidomide|pomalidomide|melphalan|ixazomib",
    ),
]


def classify(t: dict) -> tuple[str, str] | None:
    text = " ".join(t["interventions"]) + " " + (t["title"] or "")
    for cls, target, rx in CLASSES:
        if re.search(rx, text, re.IGNORECASE):
            return cls, target
    return None


def therapies(trials: list[dict]) -> dict:
    rows = defaultdict(
        lambda: {
            "trials": 0,
            "phase3": 0,
            "sponsors": Counter(),
            "industry": 0,
            "since": 9999,
            "nct": [],
            "excl": Counter(),
        }
    )
    for t in trials:
        c = classify(t)
        if not c:
            continue
        r = rows[f"{c[0]}|{c[1]}"]
        r["trials"] += 1
        r["phase3"] += "PHASE3" in t["phase"]
        r["sponsors"][t["lead"]] += 1
        r["industry"] += t["lead_class"] == "INDUSTRY"
        y = int(t["start"][:4]) if t["start"][:4].isdigit() else 9999
        r["since"] = min(r["since"], y)
        r["nct"].append(t["nct"])
        txt = t["elig"]
        for key, _, rx, _ in EXCL:
            if rx and re.search(
                rx, txt if key in ("renal", "ecog", "liver", "cytopenia") else exclusion_text(txt), re.IGNORECASE
            ):
                r["excl"][key] += 1
    return {
        k: {
            "class": k.split("|")[0],
            "target": k.split("|")[1],
            "trials": v["trials"],
            "phase3": v["phase3"],
            "industry_share": round(v["industry"] / v["trials"], 3),
            "first_start": v["since"],
            "sponsors": most_common(v["sponsors"], 6),
            "nct": v["nct"][:20],
            "exclusion_share": {x: round(n / v["trials"], 3) for x, n in v["excl"].items()},
        }
        for k, v in sorted(rows.items(), key=lambda kv: -kv[1]["trials"])
    }


def _fisher(a, b, c, d):
    from scipy.stats import fisher_exact

    odds, pv = fisher_exact([[a, b], [c, d]])
    return float(odds), float(pv)


def hypotheses(trials, p3, flow) -> dict:
    """Pre-registered questions. Each is written here, hashed into `sealed` before results are computed, and reported
    whichever way it comes out. Exact tests; Holm correction across the family."""
    import hashlib

    def has(t, key):
        rx = next(x[2] for x in EXCL if x[0] == key)
        txt = t["elig"] if key in ("renal", "ecog", "liver", "cytopenia") else exclusion_text(t["elig"])
        return bool(re.search(rx, txt, re.IGNORECASE))

    def yr(t):
        return int(t["start"][:4]) if t["start"][:4].isdigit() else None

    novel = [t for t in trials if (classify(t) or ("", ""))[0] in ("CAR-T", "Bispecific")]
    older = [t for t in trials if (classify(t) or ("", ""))[0] == "Older backbone"]
    ind = [t for t in p3 if t["lead_class"] == "INDUSTRY"]
    aca = [t for t in p3 if t["lead_class"] != "INDUSTRY"]
    new = [t for t in p3 if (yr(t) or 0) >= 2018]
    old = [t for t in p3 if yr(t) and yr(t) < 2018]
    H = [
        (
            "H1",
            "Industry-led phase 3 trials cap age less often than non-industry trials",
            "age cap present",
            ind,
            aca,
            lambda t: bool(t["max_age"]),
            "less",
        ),
        (
            "H2",
            "Phase 3 trials started 2018 or later exclude prior cancers more often than earlier ones",
            "prior-cancer exclusion",
            new,
            old,
            lambda t: has(t, "prior_cancer"),
            "greater",
        ),
        (
            "H3",
            "CAR-T and bispecific trials exclude heart disease more often than older-backbone trials",
            "cardiac exclusion",
            novel,
            older,
            lambda t: has(t, "cardiac"),
            "greater",
        ),
        (
            "H4",
            "CAR-T and bispecific trials exclude CNS involvement more often than older-backbone trials",
            "CNS exclusion",
            novel,
            older,
            lambda t: has(t, "cns"),
            "greater",
        ),
        (
            "H5",
            "CAR-T and bispecific trials exclude active infection more often than older-backbone trials",
            "infection exclusion",
            novel,
            older,
            lambda t: has(t, "infection"),
            "greater",
        ),
        (
            "H6",
            "Phase 3 trials started 2018 or later cap age less often than earlier ones",
            "age cap present",
            new,
            old,
            lambda t: bool(t["max_age"]),
            "less",
        ),
    ]
    sealed = hashlib.sha256(json.dumps([[h[0], h[1], h[2], h[6]] for h in H]).encode()).hexdigest()
    from scipy.stats import fisher_exact

    out = []
    for hid, text, measure, A, B, f, alt in H:
        a, c = sum(map(f, A)), sum(map(f, B))
        odds, pv = fisher_exact([[a, len(A) - a], [c, len(B) - c]], alternative=alt)
        out.append(
            {
                "id": hid,
                "hypothesis": text,
                "measure": measure,
                "alternative": alt,
                "group_a": {"n": len(A), "yes": a, "share": round(a / max(1, len(A)), 3)},
                "group_b": {"n": len(B), "yes": c, "share": round(c / max(1, len(B)), 3)},
                "odds_ratio": None if math.isnan(odds) or math.isinf(odds) else round(float(odds), 3),
                "p": float(pv),
            }
        )
    order = sorted(range(len(out)), key=lambda i: out[i]["p"])
    m, running = len(out), 0.0
    for rank, i in enumerate(order):
        running = max(running, min(1.0, (m - rank) * out[i]["p"]))
        out[i]["p_holm"] = round(running, 5)
        out[i]["p"] = round(out[i]["p"], 5)
        out[i]["verdict"] = "supported" if running < 0.05 else "not supported"
    # H7: is citation inside research groups more than chance? permutation-free check against group sizes
    within = sum(k for (a, b), k in flow.items() if a == b)
    total = sum(flow.values()) or 1
    out.append(
        {
            "id": "H7",
            "hypothesis": "Investigators cite their own research group more than its share of all "
            "between-group citation would predict",
            "measure": "within-group citation share",
            "observed": round(within / total, 3),
            "verdict": "descriptive only (no null model built)",
        }
    )
    return {
        "sealed_sha256": sealed,
        "family": "Holm, alpha 0.05, one-sided exact tests",
        "results": out,
        "groups": {
            "novel": "CAR-T or bispecific (any phase 2/3)",
            "older": "PI/IMiD/alkylator backbone (any phase 2/3)",
            "new": "phase 3 started 2018+",
            "old": "phase 3 started before 2018",
        },
    }


def cite_graph(works: list[dict], internal: Counter) -> dict:
    """For the most cited works: what each cites and what cites it, inside the harvested set."""
    by = {w["id"]: w for w in works}
    cited_by = defaultdict(list)
    for w in works:
        for r in w.get("referenced_works", []):
            if r in by:
                cited_by[r].append(w["id"])
    top = sorted(works, key=lambda w: -w["cited_by_count"])[:150]

    def brief(w):
        return {
            "id": w["id"],
            "title": w["title"],
            "year": w["publication_year"],
            "cites": w["cited_by_count"],
            "doi": w.get("doi"),
            "authors": [a["author"]["display_name"] for a in w["authorships"][:3]],
        }

    nodes = {}
    for w in top:
        refs = [r for r in w.get("referenced_works", []) if r in by]
        cb = sorted(cited_by[w["id"]], key=lambda x: -by[x]["cited_by_count"])
        nodes[w["id"]] = brief(w) | {
            "journal": ((w.get("primary_location") or {}).get("source") or {}).get("display_name"),
            "funders": [f.get("display_name") for f in (w.get("funders") or [])][:6],
            "refs": [brief(by[r]) for r in sorted(refs, key=lambda x: -by[x]["cited_by_count"])[:12]],
            "cited_by": [brief(by[x]) for x in cb[:12]],
            "cited_by_in_set": len(cb),
            "refs_in_set": len(refs),
        }
    return {"nodes": nodes, "order": [w["id"] for w in top]}


if __name__ == "__main__":
    from localguide.cliargs import paths

    raw, dest = paths("python -m localguide.research.analyze <harvest-dir> <out.json>", 2, 2)
    out = analyze(raw)
    dest.write_text(json.dumps(out))
    print(json.dumps(out["counts"]))
