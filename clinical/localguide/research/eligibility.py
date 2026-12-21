"""Pull eligibility thresholds out of free-text criteria, one line at a time.

The first version of this read across lines and produced an age cap of 75 from "positive pregnancy test for
women of childbearing age", a neutrophil floor of 1.0 from "ECOG performance status 0, 1 or 2", and a
performance-status cap from a line about the stem-cell *donor*. Matching within a single criterion line, and
requiring each line to be about the patient and to name a unit where one is expected, is what fixes it.
"""

import re

NUM = r"(\d+(?:\.\d+)?)"
NOT_PATIENT = re.compile(
    r"\b(donor|caregiver|partner|pregnan|childbearing|breast-?feed|contracept|"
    r"father|mother|sperm|fetus|lactat)\w*",
    re.I,
)
UNIT = r"(?:\s*(?:x\s*10|×\s*10|,000|000)\s*\^?\s*\d*\s*/?\s*(?:l|mm|ul|µl|mcl|cumm)?|\s*k\s*/|\s*g/l|\s*/\s*(?:mm|ul|µl|mcl|l)\b)"

RULES = {
    "age_cap": (
        re.compile(r"\bage[ds]?\b|\byears?\s+(?:of\s+age|old)\b", re.I),
        [
            re.compile(
                r"(?:<|less than|under|up to|no more than|not? (?:more|greater|older) than|≤|<=|-|to)\s*"
                + NUM
                + r"\s*years?",
                re.I,
            ),
            re.compile(r"\bage[ds]?\b[^.\n]{0,20}?(?:<|≤|<=|up to|no more than)\s*" + NUM, re.I),
        ],
    ),
    "egfr_min": (
        re.compile(r"creatinine clearance|crcl|egfr|glomerular filtration", re.I),
        [re.compile(r"(?:≥|>=|>|at least|greater than|more than|of)\s*" + NUM, re.I)],
    ),
    "creat_max": (
        re.compile(r"creatinine", re.I),
        [re.compile(r"(?:≤|<=|<|less than|no more than|not? exceed\w*)\s*" + NUM, re.I)],
    ),
    "ecog_max": (re.compile(r"\becog\b|performance status|\bkarnofsky\b|\bwho\s+(?:ps|performance)", re.I), None),
    "plt_min": (re.compile(r"platelet", re.I), [re.compile(r"(?:≥|>=|>|at least|greater than)\s*" + NUM + UNIT, re.I)]),
    "anc_min": (
        re.compile(r"absolute neutrophil|\bneutrophil\b|\banc\b", re.I),
        [re.compile(r"(?:≥|>=|>|at least|greater than)\s*" + NUM + r"(?:" + UNIT + r")?", re.I)],
    ),
}
SANE = {
    "age_cap": (50, 90),
    "egfr_min": (15, 90),
    "creat_max": (0.8, 5),
    "ecog_max": (0, 4),
    "plt_min": (30, 200),
    "anc_min": (0.5, 3),
}


def _ecog(line):
    """The worst performance status a trial will accept.

    These lines are written several ways and each way has bitten this function once: a list ("0, 1 or 2"),
    a range ("0-2"), a bound ("<= 2", "less than 3"), and an exclusion stated on its own line ("performance
    status >= 3"), which is a floor for being turned away rather than a ceiling for being let in. Splitting
    on commas broke the list form; reading every digit nearby broke on "ECOG 0-2, survival expected greater
    than 3 months". So: look only just after the phrase, read one list or range or bound, and ignore a
    clause whose comparator points upward.
    """
    if re.search(r"karnofsky", line, re.I):
        return None  # a different scale; not converted here
    m = re.search(r"\becog\b|performance status|\bwho\s+(?:ps|performance)", line, re.I)
    win = line[m.end() :][:70]
    if re.match(r"\s*(?:\(\w+\)\s*)?(?:≥|>=|>|at least|greater than)", win):
        return None  # an exclusion line, not an admission limit
    strict = re.match(r"\s*(?:\(\w+\)\s*)?(?:<|less than)(?!\s*or\s*equal)", win)
    # separators stack: "0, 1, or 2" puts a comma and an "or" between the same pair
    g = re.search(r"([0-4](?:\s*,?\s*(?:-|–|to|or)?\s*[0-4])*)", win)
    if not g:
        return None
    worst = max(int(d) for d in re.findall(r"[0-4]", g.group(1)))
    return float(worst - 1) if strict and worst > 0 else float(worst)


def lines(text):
    out = []
    for raw in re.split(r"\n", text):
        s = re.sub(r"\\", "", raw).strip(" *-\t")
        s = re.sub(r"^\d+[.)]\s*", "", s)
        if s:
            out.append(s)
    return out


def thresholds(text):
    """The strictest value each criterion is given, over the lines that are about the patient."""
    got = {}
    for line in lines(text):
        if NOT_PATIENT.search(line):
            continue
        for key, (subject, pats) in RULES.items():
            if not subject.search(line):
                continue
            v = _ecog(line) if key == "ecog_max" else None
            if key != "ecog_max":
                # The number has to belong to this criterion, not to another one sharing the line. Search
                # only the stretch just after the subject term; a renal threshold found 60 characters along
                # a line about liver enzymes was how this failed before.
                at = subject.search(line).start()
                near = line[max(0, at - 45) : at + 90]
                for p in pats:
                    m = p.search(near)
                    if m:
                        v = float(m.group(1))
                        break
            if v is None:
                continue
            if key == "plt_min" and v > 1000:
                v /= 1000
            if key == "anc_min" and v > 100:
                v /= 1000
            lo, hi = SANE[key]
            if not (lo <= v <= hi):
                continue
            # Lab floors: keep the strictest statement, since a list may tighten a limit further down.
            # Age is the opposite. A criteria list often carves out subgroups ("patients under 50 with ...",
            # "patients under 75 with ..."), and the trial's actual ceiling is the highest of them; taking
            # the lowest turned a trial that admitted people up to 75 into one that stopped at 50.
            pick = max if key.endswith("_min") or key == "age_cap" else min
            got[key] = pick(got[key], v) if key in got else v
    # Kidney function is usually written as a choice: "creatinine <= 1.5 x ULN OR clearance >= 30".
    # Applying both as if each were required turns one criterion into two and excludes patients the trial
    # would take. The clearance figure is the specific one, so it wins when a trial states both.
    if "egfr_min" in got:
        got.pop("creat_max", None)
    return got


def thresholds_for(trial):
    """The same, preferring the registry's own structured maximum age over anything parsed from prose."""
    import re as _re

    e = trial["protocolSection"].get("eligibilityModule", {})
    got = thresholds(e.get("eligibilityCriteria", ""))
    ma = e.get("maximumAge") or ""
    if "Year" in ma:
        v = float(_re.search(r"\d+", ma).group())
        if SANE["age_cap"][0] <= v <= SANE["age_cap"][1]:
            got["age_cap"] = v
        else:
            got.pop("age_cap", None)  # the registry says there is no usable cap; prose is not better
    return got


# ------------------------------------------- scoring trials against real people


def profile(patient: dict) -> dict:
    """The handful of values a trial's declared limits can actually be checked against."""
    from .commpass import baseline, egfr_ckd_epi_2021

    age = patient.get("age")
    cr = baseline(patient, "creatinine")
    female = (patient.get("sex") or "").lower().startswith("f")
    ec = patient.get("ecog")
    if isinstance(ec, dict):
        ec = min(ec.values()) if ec else None
    if isinstance(ec, str):
        m = re.search(r"\d", ec)
        ec = float(m.group()) if m else None
    return {
        "age": age,
        "creat": cr,
        "ecog": ec,
        "egfr": egfr_ckd_epi_2021(cr, age, female) if (cr and age) else None,
        "plt": baseline(patient, "platelets"),
        "anc": baseline(patient, "anc"),
        "os_days": patient.get("os_days"),
        "dead": bool(patient.get("dead")),
    }


FIELD = {
    "age_cap": "age",
    "egfr_min": "egfr",
    "creat_max": "creat",
    "ecog_max": "ecog",
    "plt_min": "plt",
    "anc_min": "anc",
}


def excludes(person: dict, limits: dict):
    """True, False, or None when nothing this trial declares can be checked for this person.

    None matters: counting an uncheckable patient as eligible would make every trial look more open than
    it is, and counting them as excluded would do the reverse. They are left out of that trial's share.
    """
    checked = False
    for key, limit in limits.items():
        got = person.get(FIELD[key])
        if got is None:
            continue
        checked = True
        got = float(got)
        if key.endswith(("_cap", "_max")) and got > limit:
            return True
        if key.endswith("_min") and got < limit:
            return True
    return False if checked else None


def score(
    trials: list[dict], people: list[dict], min_limits: int = 2, min_checked: int = 300, min_trials: int = 100
) -> dict:
    """For each trial, the share of real patients its own limits would turn away; for each patient, the
    share of trials that would turn them away."""
    kept = []
    for t in trials:
        limits = thresholds_for(t)
        if len(limits) < min_limits:
            continue
        verdicts = [excludes(p, limits) for p in people]
        seen = [v for v in verdicts if v is not None]
        if len(seen) < min_checked:
            continue
        ps = t["protocolSection"]
        sp = ps.get("sponsorCollaboratorsModule", {}).get("leadSponsor", {})
        kept.append(
            {
                "nct": ps["identificationModule"]["nctId"],
                "title": ps["identificationModule"].get("briefTitle", "")[:90],
                "phase": ps.get("designModule", {}).get("phases", []),
                "industry": sp.get("class") == "INDUSTRY",
                "limits": limits,
                "excluded_share": sum(seen) / len(seen),
                "checked": len(seen),
                "verdicts": verdicts,
            }
        )
    per_person = []
    for i in range(len(people)):
        seen = [t["verdicts"][i] for t in kept if t["verdicts"][i] is not None]
        per_person.append(sum(seen) / len(seen) if len(seen) >= min_trials else None)
    return {"trials": kept, "turned_away_share": per_person}
