"""Harvest the public research record on myeloma, its comorbidities and the factors that influence it.

Sources (both free, no key):
  OpenAlex      works, authors, institutions, funders, citations (https://api.openalex.org, CC0)
  ClinicalTrials.gov v2   registered studies: sponsors, collaborators, overall officials and their sites

Every response is saved verbatim with the URL and the time it was fetched, so each graph edge built from it
can point back to the exact record. Only public professional data is kept: names as published, affiliations,
publications, trial roles and declared funders. Nothing about anyone's private life.

Usage: python -m localguide.research.harvest OUT_DIR [--per-topic 150] [--recent 60]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

MAILTO = os.environ.get("OPENALEX_MAILTO", "")  # OpenAlex polite pool; set your own address
UA = f"localguide-research/0.1 (mailto:{MAILTO})"

# Topic id -> (group, OpenAlex title/abstract search). Groups: core disease, precursor states, comorbidities and
# complications, influencing factors (exposures, host, social), therapy classes.
TOPICS: dict[str, tuple[str, str]] = {
    "mm": ("core", '"multiple myeloma"'),
    "mm_diagnosis_criteria": ("core", '"multiple myeloma" AND (criteria OR "myeloma-defining")'),
    "mm_staging_risk": ("core", '"multiple myeloma" AND ("staging system" OR "high-risk" OR cytogenetic)'),
    "mm_mrd": ("core", '"multiple myeloma" AND ("minimal residual disease" OR "measurable residual disease")'),
    "mm_response": ("core", '"multiple myeloma" AND "response criteria"'),
    "mgus": ("precursor", '"monoclonal gammopathy of undetermined significance"'),
    "smm": ("precursor", '"smoldering multiple myeloma" OR "smouldering myeloma"'),
    "mgcs": (
        "precursor",
        '"monoclonal gammopathy of clinical significance" OR "monoclonal gammopathy of renal significance"',
    ),
    "al_amyloidosis": ("comorbidity", '"AL amyloidosis" OR "light chain amyloidosis"'),
    "cast_nephropathy": (
        "comorbidity",
        'myeloma AND ("cast nephropathy" OR "renal impairment" OR "acute kidney injury")',
    ),
    "bone_disease": (
        "comorbidity",
        'myeloma AND ("bone disease" OR "skeletal-related" OR osteolytic OR denosumab OR bisphosphonate)',
    ),
    "anemia": ("comorbidity", "myeloma AND anemia"),
    "hypercalcemia": ("comorbidity", "myeloma AND hypercalcemia"),
    "infection": ("comorbidity", 'myeloma AND (infection OR hypogammaglobulinemia OR "immunoglobulin replacement")'),
    "vte": ("comorbidity", "myeloma AND (thrombosis OR thromboembolism OR thromboprophylaxis)"),
    "neuropathy": ("comorbidity", 'myeloma AND "peripheral neuropathy"'),
    "cardiac": ("comorbidity", 'myeloma AND (cardiotoxicity OR "heart failure" OR cardiovascular)'),
    "crs_icans": ("comorbidity", 'myeloma AND ("cytokine release syndrome" OR "neurotoxicity" OR ICANS)'),
    "second_cancer": ("comorbidity", 'myeloma AND ("second primary malignancy" OR "second primary malignancies")'),
    "frailty": ("host", 'myeloma AND (frailty OR "geriatric assessment" OR elderly)'),
    "ckd": ("host", 'myeloma AND "chronic kidney disease"'),
    "diabetes_obesity": ("host", 'myeloma AND (obesity OR "body mass index" OR diabetes OR metformin)'),
    "race_disparity": ("social", 'myeloma AND (racial OR disparities OR "African American" OR "Black patients")'),
    "access_cost": ("social", 'myeloma AND ("financial toxicity" OR "access to care" OR "cost-effectiveness")'),
    "family_genetics": ("host", 'myeloma AND ("familial" OR "germline" OR "genome-wide association" OR heritability)'),
    "exposures": (
        "exposure",
        'myeloma AND (pesticide OR benzene OR "Agent Orange" OR "World Trade Center" OR radiation)',
    ),
    "inflammation_immune": (
        "host",
        'myeloma AND ("bone marrow microenvironment" OR "immune dysfunction" OR autoimmune)',
    ),
    "anti_cd38": ("therapy", "myeloma AND (daratumumab OR isatuximab)"),
    "pi_imid": ("therapy", "myeloma AND (bortezomib OR carfilzomib OR lenalidomide OR pomalidomide)"),
    "transplant": (
        "therapy",
        'myeloma AND ("autologous stem cell transplant" OR "autologous stem-cell transplantation")',
    ),
    "car_t": ("therapy", 'myeloma AND ("CAR T" OR "chimeric antigen receptor" OR idecabtagene OR ciltacabtagene)'),
    "bispecific": ("therapy", "myeloma AND (bispecific OR teclistamab OR talquetamab OR elranatamab OR linvoseltamab)"),
    "bcma_adc": ("therapy", 'myeloma AND (belantamab OR "antibody-drug conjugate")'),
}

WORK_FIELDS = (
    "id,doi,title,publication_year,cited_by_count,authorships,primary_location,funders,awards,"
    "referenced_works,type,is_retracted,mesh,primary_topic"
)


def _get(url: str, tries: int = 4) -> dict:
    for k in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.loads(r.read())
        except Exception:
            if k == tries - 1:
                raise
            time.sleep(2**k)
    raise RuntimeError("unreachable")


class Store:
    """Raw responses, one file each, named by the hash of the URL; a manifest lists URL, time, bytes, sha256."""

    def __init__(self, out: Path):
        self.out = out
        (out / "raw").mkdir(parents=True, exist_ok=True)
        self.manifest = []
        self.bytes = 0

    def fetch(self, url: str, kind: str, key: str) -> dict:
        h = hashlib.sha256(url.encode()).hexdigest()[:16]
        f = self.out / "raw" / f"{kind}-{h}.json"
        if f.exists():
            data = json.loads(f.read_text())
        else:
            data = _get(url)
            f.write_text(json.dumps(data))
            time.sleep(0.12)
        b = f.stat().st_size
        self.bytes += b
        self.manifest.append(
            {
                "kind": kind,
                "key": key,
                "url": url,
                "file": f.name,
                "bytes": b,
                "sha256": hashlib.sha256(f.read_bytes()).hexdigest(),
                "fetched": datetime.fromtimestamp(f.stat().st_mtime, timezone.utc).isoformat(),
            }
        )
        return data


def openalex_works(st: Store, topic: str, search: str, n: int, years: str, sort: str) -> list[dict]:
    out, page = [], 1
    while len(out) < n:
        q = {
            "filter": f"title_and_abstract.search:{search},publication_year:{years},type:article|review",
            "sort": sort,
            "per_page": min(200, n),
            "page": page,
            "select": WORK_FIELDS,
        } | ({"mailto": MAILTO} if MAILTO else {})
        url = "https://api.openalex.org/works?" + urllib.parse.urlencode(q, safe=":,|")
        d = st.fetch(url, "openalex", f"{topic}:{years}:{page}")
        res = d.get("results", [])
        out += res
        if len(res) < q["per_page"]:
            break
        page += 1
    return out[:n]


def trials(st: Store) -> list[dict]:
    fields = (
        "NCTId,BriefTitle,OfficialTitle,Phase,OverallStatus,StartDate,PrimaryCompletionDate,EnrollmentCount,"
        "LeadSponsorName,LeadSponsorClass,CollaboratorName,CollaboratorClass,OverallOfficialName,"
        "OverallOfficialAffiliation,OverallOfficialRole,InterventionName,Condition,ReferenceCitation,"
        "ReferencePMID,ReferenceType,LocationFacility,LocationCountry,EligibilityCriteria,MinimumAge,MaximumAge,"
        "DesignMasking,DesignAllocation,PrimaryOutcomeMeasure,SecondaryOutcomeMeasure,HasResults"
    )
    out, token = [], None
    for phase in ("PHASE3", "PHASE2"):
        token = None
        while True:
            q = {
                "query.cond": "multiple myeloma OR smoldering myeloma OR MGUS OR AL amyloidosis",
                "filter.advanced": f"AREA[Phase]{phase}",
                "pageSize": 200,
                "fields": fields,
                "countTotal": "true",
            }
            if token:
                q["pageToken"] = token
            url = "https://clinicaltrials.gov/api/v2/studies?" + urllib.parse.urlencode(q)
            d = st.fetch(url, "ctgov", f"{phase}:{token or 0}")
            out += d.get("studies", [])
            token = d.get("nextPageToken")
            if not token:
                break
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("out", type=Path)
    ap.add_argument("--per-topic", type=int, default=150, help="most-cited works per topic since 2000")
    ap.add_argument("--recent", type=int, default=60, help="most-cited works per topic since 2023")
    a = ap.parse_args(argv)
    t0 = time.time()
    st = Store(a.out)
    works: dict[str, dict] = {}
    topic_of: dict[str, list[str]] = {}
    for tid, (_, search) in TOPICS.items():
        for years, n in (("2000-2026", a.per_topic), ("2023-2026", a.recent)):
            for w in openalex_works(st, tid, search, n, years, "cited_by_count:desc"):
                works[w["id"]] = w
                topic_of.setdefault(w["id"], [])
                if tid not in topic_of[w["id"]]:
                    topic_of[w["id"]].append(tid)
        print(f"{tid:22s} works so far {len(works):6d}  {st.bytes / 1e6:6.1f} MB  {time.time() - t0:5.0f}s", flush=True)
    tr = trials(st)
    print(f"trials {len(tr)}", flush=True)
    (a.out / "works.json").write_text(
        json.dumps({"topics": TOPICS, "topic_of": topic_of, "works": list(works.values())})
    )
    (a.out / "trials.json").write_text(json.dumps(tr))
    (a.out / "manifest.json").write_text(
        json.dumps(
            {
                "sources": {
                    "openalex": "https://openalex.org (CC0)",
                    "ctgov": "https://clinicaltrials.gov/data-api (public domain)",
                },
                "seconds": round(time.time() - t0, 1),
                "bytes": st.bytes,
                "responses": st.manifest,
            },
            indent=0,
        )
    )
    print(f"done: {len(works)} works, {len(tr)} trials, {st.bytes / 1e6:.1f} MB, {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
