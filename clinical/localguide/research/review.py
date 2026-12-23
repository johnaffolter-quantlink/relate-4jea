"""Review layers over the harvested literature, stacked so each uses the one below:

  L2 tag        dictionary entities in each abstract (drug, target, cytogenetics, comorbidity, endpoint, design,
                population, group, trial); every tag keeps the span it matched
  L3 grade      a rule-based evidence grade A-E per paper, with the reasons that produced it
  L4 efficacy   hazard ratios with intervals, median survival, response and MRD rates, each with its sentence
  L5 align      paper -> registered trial (NCT id or acronym), drug -> therapy class -> target,
                published author -> trial official
  L6 themes     tag communities in the co-occurrence graph; each paper placed in its closest theme
  L7 insights   multi-hop chains across papers, trials, sponsors, eligibility, enrolment and real patients

Deterministic: same inputs give the same output. Pattern matching is approximate; the grade is a screen for
reading order, not a verdict on a paper.
"""

from __future__ import annotations

import glob
import json
import re
import statistics
import unicodedata
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path

from ..stable import top

DISEASE = re.compile(r"myeloma|gammopath|plasma.?cell|amyloidosis|plasmacytoma", re.IGNORECASE)

# entity id -> (class, regex). Drug entries also name a therapy class and target for alignment.
ENT: dict[str, tuple[str, str]] = {}
DRUG: dict[str, tuple[str, str]] = {}


def _d(eid, rx, cls, target):
    ENT[eid] = ("drug", rx)
    DRUG[eid] = (cls, target)


for eid, rx, cls, tgt in [
    ("daratumumab", r"daratumumab|\bdara\b", "anti-CD38", "CD38"),
    ("isatuximab", r"isatuximab|\bisa-", "anti-CD38", "CD38"),
    ("bortezomib", r"bortezomib|velcade", "proteasome inhibitor", "proteasome"),
    ("carfilzomib", r"carfilzomib|kyprolis", "proteasome inhibitor", "proteasome"),
    ("ixazomib", r"ixazomib", "proteasome inhibitor", "proteasome"),
    ("lenalidomide", r"lenalidomide|revlimid", "IMiD", "cereblon"),
    ("pomalidomide", r"pomalidomide", "IMiD", "cereblon"),
    ("thalidomide", r"thalidomide", "IMiD", "cereblon"),
    ("iberdomide", r"iberdomide", "CELMoD", "cereblon"),
    ("mezigdomide", r"mezigdomide", "CELMoD", "cereblon"),
    ("melphalan", r"melphalan", "alkylator", "DNA"),
    ("cyclophosphamide", r"cyclophosphamide", "alkylator", "DNA"),
    ("dexamethasone", r"dexamethasone", "steroid", "GR"),
    ("elotuzumab", r"elotuzumab", "anti-SLAMF7", "SLAMF7"),
    ("selinexor", r"selinexor", "XPO1 inhibitor", "XPO1"),
    ("venetoclax", r"venetoclax", "BCL-2 inhibitor", "BCL-2"),
    ("panobinostat", r"panobinostat", "HDAC inhibitor", "HDAC"),
    ("belantamab", r"belantamab", "ADC", "BCMA"),
    ("idecabtagene", r"idecabtagene|ide-cel|bb2121", "CAR-T", "BCMA"),
    ("ciltacabtagene", r"ciltacabtagene|cilta-cel|lcar-b38m|jnj-4528", "CAR-T", "BCMA"),
    ("teclistamab", r"teclistamab", "bispecific", "BCMA"),
    ("elranatamab", r"elranatamab", "bispecific", "BCMA"),
    ("linvoseltamab", r"linvoseltamab", "bispecific", "BCMA"),
    ("talquetamab", r"talquetamab", "bispecific", "GPRC5D"),
    ("cevostamab", r"cevostamab", "bispecific", "FcRH5"),
    ("denosumab", r"denosumab", "bone agent", "RANKL"),
    ("zoledronic_acid", r"zoledron", "bone agent", "osteoclast"),
    ("asct", r"autologous (stem[- ]cell )?transplant|\basct\b|\bhdt\b", "transplant", "marrow"),
]:
    _d(eid, rx, cls, tgt)

for eid, cls, rx in [
    ("BCMA", "target", r"\bbcma\b|b-cell maturation antigen"),
    ("GPRC5D", "target", r"gprc5d"),
    ("FcRH5", "target", r"fcrh5"),
    ("CD38", "target", r"\bcd38\b"),
    ("SLAMF7", "target", r"slamf7|cs1\b"),
    ("del17p", "cytogenetic", r"del\s?\(?17p\)?|17p deletion|deletion 17p"),
    ("t(4;14)", "cytogenetic", r"t\s?\(4;\s?14\)"),
    ("t(11;14)", "cytogenetic", r"t\s?\(11;\s?14\)"),
    ("t(14;16)", "cytogenetic", r"t\s?\(14;\s?16\)"),
    ("1q gain", "cytogenetic", r"1q21|gain\s?\(?1q|1q gain|amp\s?\(?1q|\+1q"),
    ("del1p", "cytogenetic", r"del\s?\(?1p"),
    ("TP53", "cytogenetic", r"\btp53\b|\bp53\b"),
    ("hyperdiploid", "cytogenetic", r"hyperdiploid"),
    (
        "renal",
        "comorbidity",
        r"renal (impairment|insufficiency|failure)|kidney (injury|failure|disease)|cast nephropathy|dialysis",
    ),
    ("amyloidosis", "comorbidity", r"amyloidosis"),
    ("infection", "comorbidity", r"\binfection|sepsis|pneumonia|covid"),
    ("thrombosis", "comorbidity", r"thrombo(sis|embolism)|\bvte\b"),
    ("neuropathy", "comorbidity", r"neuropath"),
    ("cardiac", "comorbidity", r"cardiac|cardiotox|heart failure|cardiovascular"),
    ("bone_disease", "comorbidity", r"bone disease|skeletal|osteolytic|fracture|lytic lesion"),
    ("anemia", "comorbidity", r"an(a)?emia"),
    ("hypercalcemia", "comorbidity", r"hypercalc"),
    ("frailty", "comorbidity", r"frail"),
    ("CRS", "comorbidity", r"cytokine release syndrome|\bcrs\b"),
    ("neurotoxicity", "comorbidity", r"icans|neurotoxicit"),
    ("second_cancer", "comorbidity", r"second primary malignan"),
    ("diabetes", "comorbidity", r"diabet"),
    ("obesity", "comorbidity", r"obes|body mass index|\bbmi\b"),
    ("OS", "endpoint", r"overall survival|\bos\b"),
    ("PFS", "endpoint", r"progression[- ]free survival|\bpfs\b"),
    ("ORR", "endpoint", r"overall response rate|\borr\b"),
    ("MRD", "endpoint", r"minimal residual disease|measurable residual disease|\bmrd\b"),
    ("CR", "endpoint", r"complete response"),
    ("QoL", "endpoint", r"quality of life|patient-reported"),
    ("safety", "endpoint", r"adverse event|toxicit|safety"),
    ("phase3", "design", r"phase (3|iii)\b"),
    ("phase2", "design", r"phase (2|ii)\b"),
    ("phase1", "design", r"phase (1|i)\b"),
    ("randomized", "design", r"randomi[sz]ed"),
    ("double_blind", "design", r"double[- ]blind|placebo-controlled"),
    ("open_label", "design", r"open[- ]label"),
    ("meta_analysis", "design", r"meta-analys|systematic review"),
    ("retrospective", "design", r"retrospective"),
    ("real_world", "design", r"real-world|registry|population-based|seer"),
    ("prospective", "design", r"prospective"),
    ("case_report", "design", r"case report|we (report|describe) a (case|patient)"),
    ("preclinical", "design", r"\bmice\b|murine|xenograft|cell lines?\b|in vitro"),
    ("guideline", "design", r"guideline|consensus|recommendation|working group"),
    ("review", "design", r"\bthis review\b|we review|narrative review|\boverview\b"),
    ("NDMM", "population", r"newly diagnosed"),
    ("RRMM", "population", r"relapsed|refractory"),
    ("transplant_eligible", "population", r"transplant[- ]eligible"),
    ("transplant_ineligible", "population", r"transplant[- ]ineligible|not eligible for (transplant|asct)"),
    ("elderly", "population", r"elderly|older (adults|patients)|aged (65|70|75)"),
    ("high_risk", "population", r"high[- ]risk"),
    ("SMM", "population", r"smoldering|smouldering"),
    ("MGUS", "population", r"\bmgus\b|monoclonal gammopathy of undetermined"),
    ("Black", "population", r"\bblack\b|african american|racial"),
    ("IFM", "group", r"\bifm\b|intergroupe francophone"),
    ("EMN", "group", r"\bemn\b|european myeloma network"),
    ("HOVON", "group", r"hovon"),
    ("GIMEMA", "group", r"gimema"),
    ("PETHEMA", "group", r"pethema|\bgem\d"),
    ("UK_Myeloma", "group", r"myeloma xi|myeloma ix|ncri|ukmf"),
    ("IMWG", "group", r"\bimwg\b|international myeloma working group"),
    ("MMRF", "group", r"\bmmrf\b|commpass"),
    ("ECOG_ACRIN", "group", r"ecog-acrin|e1a11|e4a03"),
    ("SWOG", "group", r"\bswog\b|s0777"),
    ("GMMG", "group", r"\bgmmg\b"),
    ("BMT_CTN", "group", r"bmt ctn|stamina"),
]:
    ENT[eid] = (cls, rx)

RX = {k: re.compile(v, re.IGNORECASE) for k, (_, v) in ENT.items()}


def abstract(inv: dict | None) -> str:
    if not inv:
        return ""
    pos = sorted((i, w) for w, ix in inv.items() for i in ix)
    return " ".join(w for _, w in pos)


def sentences(t: str) -> list[str]:
    return re.split(r"(?<=[.;])\s+(?=[A-Z(])", t)


NUM = r"(\d+(?:\.\d+)?)"
HR = re.compile(
    r"(hazard ratio|\bHR\b)[^0-9]{0,25}"
    + NUM
    + r"[^0-9]{0,40}?(?:95%\s?(?:CI|confidence interval)|CI)[^0-9]{0,8}"
    + NUM
    + r"\s*(?:-|–|to|,)\s*"
    + NUM,
    re.IGNORECASE,
)
MED = re.compile(
    r"median (progression-free survival|PFS|overall survival|OS)[^.;]{0,90}?"
    + NUM
    + r"\s*(?:months|mo)?\s*(?:vs\.?|versus|and|compared with)\s*"
    + NUM
    + r"\s*(?:months|mo)",
    re.IGNORECASE,
)
RATE = re.compile(
    r"(overall response rate|ORR|MRD[- ]negativ\w*|complete response(?: or better)? rate|"
    r"(?:≥|>=)\s?CR|VGPR or better)[^.;%]{0,60}?" + NUM + r"\s?%",
    re.IGNORECASE,
)
NPAT = re.compile(r"(\d{1,3}(?:,\d{3})+|\d{2,5})\s+(?:patients|participants|subjects|individuals|cases)", re.IGNORECASE)


def tag(text: str) -> dict[str, dict]:
    out = {}
    for k, rx in RX.items():
        m = rx.search(text)
        if m:
            a = max(0, m.start() - 50)
            out[k] = {"class": ENT[k][0], "span": text[a : m.end() + 50]}
    return out


def _nearest_endpoint(before: str) -> str:
    """The endpoint named closest before the hazard ratio, so 'PFS (HR 0.37) and OS (HR 0.63)' reads correctly."""
    hits = [(m.end(), "OS") for m in re.finditer(r"overall survival|\bOS\b", before, re.IGNORECASE)]
    hits += [
        (m.end(), "PFS")
        for m in re.finditer(r"progression[- ]free|\bPFS\b|progression or death", before, re.IGNORECASE)
    ]
    hits += [(m.end(), "EFS") for m in re.finditer(r"event[- ]free|\bEFS\b", before, re.IGNORECASE)]
    return max(hits)[1] if hits else "other"


def efficacy(text: str) -> list[dict]:
    rows = []
    for s in sentences(text):
        for m in HR.finditer(s):
            hr, lo, hi = map(float, m.groups()[1:4])
            if 0 < lo <= hr <= hi < 20:
                ep = _nearest_endpoint(s[: m.start()][-140:] + " " + s[m.start() : m.end()])
                rows.append(
                    {
                        "kind": "HR",
                        "endpoint": ep,
                        "value": hr,
                        "lo": lo,
                        "hi": hi,
                        "significant": hi < 1 or lo > 1,
                        "sentence": s[:400],
                    }
                )
        for m in MED.finditer(s):
            ep = "OS" if m.group(1).lower() in ("overall survival", "os") else "PFS"
            rows.append(
                {"kind": "median", "endpoint": ep, "a": float(m.group(2)), "b": float(m.group(3)), "sentence": s[:400]}
            )
        for m in RATE.finditer(s):
            v = float(m.group(2))
            if v <= 100:
                rows.append({"kind": "rate", "endpoint": m.group(1).strip(), "value": v, "sentence": s[:400]})
    return rows


def n_patients(text: str) -> int | None:
    ns = [int(x.replace(",", "")) for x in NPAT.findall(text[:1500])]
    ns = [n for n in ns if 2 <= n <= 200000]
    return max(ns) if ns else None


def grade(tags: dict, eff: list[dict], n: int | None, w: dict) -> tuple[str, float, list[str]]:
    why = []
    t = set(tags)
    if "meta_analysis" in t:
        s, d = 5.0, "systematic review or meta-analysis"
    elif "randomized" in t and "phase3" in t:
        s, d = 5.0, "randomized phase 3"
    elif "randomized" in t:
        s, d = 4.0, "randomized"
    elif "phase2" in t or ("prospective" in t and "phase1" not in t):
        s, d = 3.0, "prospective or phase 2, not randomized"
    elif "phase1" in t:
        s, d = 2.5, "phase 1"
    elif "guideline" in t:
        s, d = 3.5, "guideline or consensus statement"
    elif "retrospective" in t or "real_world" in t:
        s, d = 2.5, "retrospective or registry"
    elif "case_report" in t:
        s, d = 1.0, "case report"
    elif "preclinical" in t:
        s, d = 1.0, "preclinical (cells or animals)"
    elif "review" in t:
        s, d = 2.0, "narrative review"
    else:
        s, d = 2.0, "design not stated in the abstract"
    why.append(f"{d}: base {s:g}")
    if n is not None:
        if n >= 300:
            s += 0.5
            why.append(f"{n} patients: +0.5")
        elif n < 50 and "preclinical" not in t:
            s -= 0.5
            why.append(f"{n} patients: -0.5")
    if any(e["kind"] == "HR" and e["endpoint"] == "OS" for e in eff):
        s += 0.5
        why.append("reports an overall-survival hazard ratio: +0.5")
    elif t & {"MRD", "ORR", "CR"} and not t & {"OS", "PFS"}:
        s -= 0.5
        why.append("surrogate endpoints only (response or MRD): -0.5")
    if "double_blind" in t:
        s += 0.5
        why.append("double-blind or placebo-controlled: +0.5")
    if w.get("is_retracted"):
        s = 0
        why.append("retracted: 0")
    g = "A" if s >= 5.5 else "B" if s >= 4.5 else "C" if s >= 3 else "D" if s >= 2 else "E"
    return g, round(s, 2), why


def norm_person(name: str) -> str | None:
    p = re.sub(r"[^A-Za-z\s-]", " ", unicodedata.normalize("NFKD", name or "")).split()
    p = [x for x in p if x.lower() not in {"md", "phd", "prof", "dr", "mbbs", "frcp", "msc", "ms", "mph", "do"}]
    return f"{p[-1].lower()} {p[0][0].lower()}" if len(p) >= 2 else None


def run(raw: Path, research: dict, commpass: dict | None) -> dict:
    W = json.loads((raw / "works.json").read_text())
    absd = {}
    pmid = {}
    for f in sorted(glob.glob(str(raw / "abstracts/*.json"))):
        for r in json.loads(Path(f).read_text()).get("results", []):
            absd[r["id"]] = abstract(r.get("abstract_inverted_index"))
            pmid[r["id"]] = (r.get("ids") or {}).get("pmid")
    acr = json.loads((raw / "ctgov_acronyms.json").read_text())
    by_acr = defaultdict(list)
    for nct, v in acr.items():
        if v["acronym"] and len(v["acronym"]) >= 4 and not v["acronym"].isdigit():
            by_acr[v["acronym"].upper()].append(nct)
    # an acronym counts as a trial name only if it is not an ordinary term (any entity pattern, or the stop list),
    # names at most 3 registered studies, and sits in a sentence that talks about a trial or study
    stop = {
        "MGUS",
        "CAR-T",
        "HSCT",
        "AHCT",
        "ASCT",
        "REVIEW",
        "APRIL",
        "DARA",
        "RENAL",
        "R/R MM",
        "RRMM",
        "NDMM",
        "BCMA CAR-T",
        "FOCUS",
        "IMPACT",
        "PRISM",
        "PALM",
        "FIRST",
        "OPTIMUM",
        "CART-BCMA",
        "ACY-1215",
        "BIPN",
    }
    by_acr = {
        a: v
        for a, v in by_acr.items()
        if a not in stop and len(v) <= 3 and not any(rx.fullmatch(a) for rx in RX.values())
    }
    acr_rx = re.compile(r"\b(" + "|".join(sorted(map(re.escape, by_acr), key=len, reverse=True)) + r")\b")
    ctx = re.compile(r"trial|study|phase|randomi", re.IGNORECASE)
    trials = {t["nct"]: t for t in research["trials_index"]}

    papers = []
    for w in W["works"]:
        if not w.get("title") or not DISEASE.search(w["title"]):
            continue
        text = (w["title"] + ". " + absd.get(w["id"], "")).strip()
        tg = tag(text)
        ef = efficacy(text)
        n = n_patients(text)
        g, score, why = grade(tg, ef, n, w)
        ncts = sorted(set(re.findall(r"NCT\d{8}", text)))
        acrs = sorted({m.group(1) for sn in sentences(text) if ctx.search(sn) for m in acr_rx.finditer(sn)})
        linked = sorted(set(ncts) | {x for a in acrs for x in by_acr[a]})
        papers.append(
            {
                "id": w["id"],
                "pmid": pmid.get(w["id"]),
                "doi": w.get("doi"),
                "title": w["title"],
                "year": w["publication_year"],
                "cites": w["cited_by_count"],
                "has_abstract": bool(absd.get(w["id"])),
                "journal": ((w.get("primary_location") or {}).get("source") or {}).get("display_name"),
                "authors": [a["author"]["display_name"] for a in w["authorships"][:6]],
                "author_keys": [
                    k for k in (norm_person(a["author"]["display_name"]) for a in w["authorships"][:30]) if k
                ],
                "funders": [f.get("display_name") for f in (w.get("funders") or [])],
                "tags": {k: v["class"] for k, v in tg.items()},
                "spans": {k: v["span"] for k, v in tg.items()},
                "efficacy": ef,
                "n": n,
                "grade": g,
                "score": score,
                "why": why,
                "trials": linked,
                "acronyms": acrs,
                "topics": W["topic_of"].get(w["id"], []),
            }
        )

    # ---- L6 themes: tag co-occurrence communities (tags in 15+ papers; design and group tags excluded)
    import networkx as nx

    cnt = Counter(t for p in papers for t in p["tags"])
    use = {t for t, n in cnt.items() if n >= 15 and ENT[t][0] not in ("design", "group")}
    co = Counter()
    for p in papers:
        for a, b in combinations(sorted(set(p["tags"]) & use), 2):
            co[(a, b)] += 1
    G = nx.Graph()
    G.add_nodes_from(sorted(use))
    for (a, b), k in sorted(co.items()):
        exp = cnt[a] * cnt[b] / len(papers)
        if k >= 5 and k > 1.5 * exp:  # lift above 1.5: together more than chance
            G.add_edge(a, b, weight=k / exp)
    comms = [
        # c is a frozenset, so equal counts came out in hash order and two runs labelled the same theme
        # differently. The tag itself breaks the tie.
        sorted(c, key=lambda t: (-cnt[t], t))
        for c in nx.algorithms.community.greedy_modularity_communities(G, weight="weight")
    ]
    comms = [c for c in comms if len(c) >= 2]
    themes = []
    for i, c in enumerate(comms):
        members = [p for p in papers if len(set(p["tags"]) & set(c)) >= 2]
        for p in members:
            p.setdefault("themes", []).append(i)
        gd = Counter(p["grade"] for p in members)
        yrs = [p["year"] for p in members]
        hrs = [e for p in members for e in p["efficacy"] if e["kind"] == "HR"]
        themes.append(
            {
                "id": i,
                "label": " · ".join(c[:4]),
                "tags": c,
                "papers": len(members),
                "median_year": statistics.median(yrs) if yrs else None,
                "grades": dict(sorted(gd.items())),
                "share_ab": round((gd["A"] + gd["B"]) / max(1, len(members)), 3),
                "hr_records": len(hrs),
                "significant_hr": sum(e["significant"] for e in hrs),
                "top": [p["id"] for p in sorted(members, key=lambda p: (-p["score"], -p["cites"]))[:8]],
            }
        )

    # ---- L5 people: published authors who are also registered trial officials
    off = defaultdict(list)
    for t in research["trials_index"]:
        for o in t["officials"]:
            k = norm_person(o[0])
            if k:
                off[k].append((t["nct"], o[1], t["lead"], t["lead_class"]))
    auth_papers = defaultdict(list)
    for p in papers:
        for k in p["author_keys"]:
            auth_papers[k].append(p["id"])
    full = defaultdict(set)  # key -> distinct full names seen in author lists (more than one: the key is ambiguous)
    for w in W["works"]:
        for au in w["authorships"][:30]:
            k = norm_person(au["author"]["display_name"])
            dn = unicodedata.normalize("NFKD", au["author"]["display_name"] or "")
            first = re.sub(r"[^A-Za-z]", "", dn.split()[0]).lower() if dn.split() else ""
            if k and len(first) > 2:  # initials are compatible with any first name, so only full first names count
                full[k].add(first)
    bridges = []
    for a in research["authors"][:120]:
        k = norm_person(a["name"])
        if k and k in off:
            ts = off[k]
            bridges.append(
                {
                    "name": a["name"],
                    "key": k,
                    "papers": len(auth_papers[k]),
                    "cites": a["cites"],
                    "trials": sorted({x[0] for x in ts}),
                    "affiliations": sorted({x[1] for x in ts if x[1]})[:3],
                    "sponsors": top(Counter(x[2] for x in ts), 5),
                    "industry_share": round(sum(x[3] == "INDUSTRY" for x in ts) / len(ts), 3),
                    "first_names_for_key": sorted(full[k])[:6],
                    "match": "likely"
                    if len(full[k]) <= 1
                    else f"ambiguous: {len(full[k])} different first names share this key",
                }
            )

    # ---- L7 multi-hop insights
    cp = commpass or {}
    lim = cp.get("trial_limits_excluding", {})
    pct = {k: round(100 * v[0] / v[1], 1) for k, v in lim.items() if v[1]}
    insights = []
    # (a) trial -> its papers -> efficacy -> its eligibility limits -> share of real patients those limits exclude
    for nct, t in trials.items():
        ps = [p for p in papers if nct in p["trials"]]
        if not ps:
            continue
        elig = next((x for x in research.get("_elig_text", {}).get(nct, []) if x), "")
        rec = {
            "nct": nct,
            "title": t["title"],
            "lead": t["lead"],
            "lead_class": t["lead_class"],
            "papers": [p["id"] for p in sorted(ps, key=lambda p: -p["cites"])[:6]],
            "hr": [dict(e, paper=p["id"]) for p in ps for e in p["efficacy"] if e["kind"] == "HR"][:6],
            "grades": dict(Counter(p["grade"] for p in ps)),
        }
        caps = research.get("_age_cap", {}).get(nct)
        if caps:
            m = re.match(r"(\d+)", caps)
            if m:
                cap = int(m.group(1))
                key = f"age over {cap}"
                rec["age_cap"] = cap
                rec["commpass_excluded_by_age_pct"] = pct.get(key)
        rec["elig_note"] = elig
        insights.append(rec)
    insights.sort(key=lambda r: -len(r["papers"]))
    # (b) comorbidity evidence gap: papers, high grades, trials screening it out, real-world prevalence
    prev = {
        "renal": ("eGFR under 40", pct.get("eGFR under 40")),
        "anemia": ("hemoglobin under 10 g/dL", _p(cp, "crab_at_baseline", "hemoglobin under 10 g/dL")),
        "hypercalcemia": ("calcium over 11 mg/dL", _p(cp, "crab_at_baseline", "calcium over 11 mg/dL")),
        "frailty": ("ECOG 3 or worse", pct.get("ECOG 3 or worse")),
    }
    elig = {e["id"]: e for e in research["eligibility"]}
    emap = {
        "renal": "renal",
        "cardiac": "cardiac",
        "neuropathy": "neuropathy",
        "infection": "infection",
        "amyloidosis": "amyloid",
        "frailty": "ecog",
        "second_cancer": "prior_cancer",
    }
    gaps = []
    for c in sorted(k for k, (cls, _) in ENT.items() if cls == "comorbidity"):
        ps = [p for p in papers if c in p["tags"]]
        ab = sum(p["grade"] in ("A", "B") for p in ps)
        e = elig.get(emap.get(c, ""), {})
        gaps.append(
            {
                "comorbidity": c,
                "papers": len(ps),
                "graded_ab": ab,
                "share_ab": round(ab / max(1, len(ps)), 3),
                "trials_screening_pct": round(100 * e["share"], 1) if e else None,
                "real_world": prev.get(c, (None, None))[0],
                "real_world_pct": prev.get(c, (None, None))[1],
            }
        )
    # (c) drug class over time: papers by class and year, with significant HR count
    cls_year = defaultdict(Counter)
    cls_hr = defaultdict(lambda: [0, 0])
    for p in papers:
        cs = {DRUG[t][0] for t in p["tags"] if t in DRUG}
        for c in cs:
            cls_year[c][p["year"]] += 1
            for e in p["efficacy"]:
                if e["kind"] == "HR":
                    cls_hr[c][0] += 1
                    cls_hr[c][1] += e["significant"]
    # (d) enrolment vs real world, from posted trial results
    enrol = research.get("_enrolment", [])
    ages = [x["age"] for x in enrol if x.get("age")]
    blk = [x["black_share"] for x in enrol if x.get("black_share") is not None]
    real_black = None
    if cp.get("demographics"):
        r = cp["demographics"]["race"]
        known = sum(v for k, v in r.items() if k not in ("not reported", "not allowed to collect"))
        real_black = round(100 * r.get("black or african american", 0) / max(1, known), 1)
    enrol_sum = {
        "trials": len(enrol),
        "median_of_trial_ages": statistics.median(ages) if ages else None,
        "median_black_pct": round(100 * statistics.median(blk), 1) if blk else None,
        "commpass_median_age": cp.get("demographics", {}).get("median_age"),
        "commpass_black_pct_of_known": real_black,
        "trials_under_5pct_black": sum(b < 0.05 for b in blk),
        "trials_with_race": len(blk),
    }

    grades = Counter(p["grade"] for p in papers)
    return {
        "counts": {
            "papers": len(papers),
            "with_abstract": sum(p["has_abstract"] for p in papers),
            "tags": sum(len(p["tags"]) for p in papers),
            "efficacy_records": sum(len(p["efficacy"]) for p in papers),
            "papers_linked_to_trials": sum(bool(p["trials"]) for p in papers),
            "grades": dict(sorted(grades.items())),
        },
        "entities": {
            k: {
                "class": c,
                "papers": cnt[k],
                **({"therapy_class": DRUG[k][0], "target": DRUG[k][1]} if k in DRUG else {}),
            }
            for k, (c, _) in ENT.items()
        },
        "themes": themes,
        "bridges": sorted(bridges, key=lambda b: -len(b["trials"])),
        "trial_chains": insights[:80],
        "comorbidity_gaps": gaps,
        # Keyed by therapy class, which comes out of a set, so these dicts filled in whatever order the hash
        # seed gave. Same contents, different key order, different file: sorted here so the artefact is the
        # same bytes on every run.
        "class_by_year": {c: dict(sorted(cls_year[c].items())) for c in sorted(cls_year)},
        "class_hr": {c: {"hr_records": cls_hr[c][0], "significant": cls_hr[c][1]} for c in sorted(cls_hr)},
        "enrolment": enrol_sum,
        "enrolment_rows": enrol,
        "papers": papers,
    }


def _p(cp, k, m):
    v = (cp.get(k) or {}).get(m)
    return round(100 * v[0] / v[1], 1) if v and v[1] else None


def enrolment(raw_results: Path) -> list[dict]:
    """Baseline characteristics of the Total group in each phase 3 trial with posted results."""
    out = []
    for f in sorted(glob.glob(str(raw_results / "*.json"))):
        for s in json.loads(Path(f).read_text())["studies"]:
            ps, r = s["protocolSection"], s.get("resultsSection", {})
            b = r.get("baselineCharacteristicsModule", {})
            groups = b.get("groups", [])
            tot = next(
                (g["id"] for g in groups if g.get("title", "").lower().startswith("total")),
                groups[-1]["id"] if groups else None,
            )
            rec = {
                "nct": ps["identificationModule"]["nctId"],
                "acronym": ps["identificationModule"].get("acronym"),
                "title": ps["identificationModule"].get("briefTitle"),
                "lead": ps.get("sponsorCollaboratorsModule", {}).get("leadSponsor", {}).get("name"),
            }
            for m in b.get("measures", []):
                title = (m.get("title") or "").lower()
                vals = [
                    (c.get("title"), x.get("value"))
                    for cl in m.get("classes", [])
                    for c in cl.get("categories", [])
                    for x in c.get("measurements", [])
                    if x.get("groupId") == tot
                ]
                if title.startswith("age") and m.get("paramType") in ("MEDIAN", "MEAN") and vals:
                    try:
                        rec["age"] = float(vals[0][1])
                        rec["age_stat"] = m["paramType"].lower()
                    except (TypeError, ValueError):
                        pass
                if "race" in title and m.get("paramType") == "COUNT_OF_PARTICIPANTS":
                    tot_n = sum(float(v) for _, v in vals if v not in (None, "NA"))
                    blk = sum(float(v) for t, v in vals if t and "black" in t.lower() and v not in (None, "NA"))
                    if tot_n:
                        rec["black_share"] = round(blk / tot_n, 4)
                        rec["race_n"] = int(tot_n)
            ae = r.get("adverseEventsModule", {})
            eg = ae.get("eventGroups", [])
            if eg:
                at = sum(g.get("seriousNumAtRisk") or 0 for g in eg)
                af = sum(g.get("seriousNumAffected") or 0 for g in eg)
                rec["serious_ae_pct"] = round(100 * af / at, 1) if at else None
            out.append(rec)
    return out


def _claims(path: Path):
    """The claims ledger, whichever way it is written.

    This argument used to be read as JSON whatever its name, and the only claims ledger in the tree is YAML,
    so the real file could never be passed: every run of this stage silently went ahead with no claims at
    all, or stopped on a decoder error. The ledger decides whether a figure in the pack is grounded, so
    running without it is worse than not running.
    """
    import yaml

    if not path.exists():
        return None
    text = path.read_text()
    if path.suffix.lower() in (".yaml", ".yml"):
        return yaml.safe_load(text)
    return json.loads(text)


if __name__ == "__main__":
    from localguide.cliargs import paths

    got = paths(
        "python -m localguide.research.review <harvest-dir> <research.json> <claims.yaml|claims.json> "
        "<out.json> [enrolment-dir]",
        4,
        5,
    )
    raw, rjson, cjson, outp = got[:4]
    research = json.loads(rjson.read_text())
    T = json.loads((raw / "trials.json").read_text())
    research["_age_cap"] = {
        s["protocolSection"]["identificationModule"]["nctId"]: s["protocolSection"]
        .get("eligibilityModule", {})
        .get("maximumAge")
        for s in T
    }
    research["_enrolment"] = enrolment(got[4]) if len(got) > 4 else []
    out = run(raw, research, _claims(cjson))
    outp.write_text(json.dumps(out))
    print(json.dumps({k: out[k] for k in ("counts", "enrolment")}, indent=1))
    for t in out["themes"]:
        print(t["papers"], t["share_ab"], t["label"])
