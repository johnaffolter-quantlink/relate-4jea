"""Entity alignment for legal citations: one canonical key per provision, aliases for lookup, authority ids for the public corpus.

canon_key('Texas Tax Code sec. 151.051(b)') == canon_key('Tex. Tax Code § 151.051') == 'stat:US-TX/tax/151.051'
canon_key('26 USC 3402')                    == canon_key('26 U.S.C. § 3402')      == 'usc:26/3402'
The key format matches the public statute corpus ids, so an aligned provision carries a verifiable authority id.
"""

from __future__ import annotations

import re

STATES = {"US-TX": "Texas", "US-CO": "Colorado", "US-CA": "California"}
USPS = {"TX": "Texas", "CO": "Colorado", "CA": "California"}
# (regex on the lowercased, punctuation-light text, code slug, state)
_CODES = [
    (r"tex(?:as|\.)? tax(?:ation)? code", "tax", "US-TX"),
    (r"tex(?:as|\.)? penal code", "penal", "US-TX"),
    (r"tex(?:as|\.)? fam(?:ily|\.)? code", "family", "US-TX"),
    (r"tex(?:as|\.)? prop(?:erty|\.)? code", "property", "US-TX"),
    (r"tex(?:as|\.)? transp(?:ortation|\.)? code", "transp", "US-TX"),
    (r"tex(?:as|\.)? civ(?:il|\.)? prac(?:tice|\.)? (?:&|and) rem(?:edies|\.)? code", "civprac", "US-TX"),
    (r"tex(?:as|\.)? bus(?:iness|\.)? (?:&|and) com(?:merce|\.)? code", "buscom", "US-TX"),
    (r"tex(?:as|\.)? health (?:&|and) safety code", "health", "US-TX"),
    (r"tex(?:as|\.)? code crim(?:inal|\.)? proc(?:edure|\.)?", "crimproc", "US-TX"),
    (r"tex(?:as|\.)? r(?:ule|\.)?s? (?:of )?civ(?:il|\.)? p(?:rocedure|\.)?", "rcivp", "US-TX"),
    (r"tex(?:as|\.)? r(?:ule|\.)?s? (?:of )?evid(?:ence|\.)?", "revid", "US-TX"),
    (r"c\.?r\.?s\.?|colo(?:rado|\.)? rev(?:ised|\.)? stat(?:utes|\.)?", "crs", "US-CO"),
    (r"cal(?:ifornia|\.)? rev(?:enue|\.)? (?:&|and) tax(?:ation|\.)? code", "rtc", "US-CA"),
    (r"cal(?:ifornia|\.)? penal code", "penal", "US-CA"),
    (r"cal(?:ifornia|\.)? civ(?:il|\.)? proc(?:edure|\.)? code", "civproc", "US-CA"),
    (r"cal(?:ifornia|\.)? civ(?:il|\.)? code", "civil", "US-CA"),
    (r"cal(?:ifornia|\.)? fam(?:ily|\.)? code", "family", "US-CA"),
    (r"cal(?:ifornia|\.)? veh(?:icle|\.)? code", "vehicle", "US-CA"),
    (r"cal(?:ifornia|\.)? health (?:&|and) saf(?:ety|\.)? code", "health", "US-CA"),
    (r"cal(?:ifornia|\.)? lab(?:or|\.)? code", "labor", "US-CA"),
]
_SEC = r"(?:§§?|sec(?:tion|\.)?s?|art(?:icle|\.)?|rule)?\s*"
_NUM = r"([0-9][0-9A-Za-z.\-]*[0-9A-Za-z]|[0-9])"


def _clean(t: str) -> str:
    return re.sub(r"\s+", " ", t.replace(" ", " ")).strip()


# Publisher and edition noise that never changes which provision is meant.
_NOISE = re.compile(
    r"\(\s*(?:west|vernon'?s?|lexis(?:nexis)?|thomson|bancroft[- ]whitney|deering'?s?|lawyers? co-?op)[^)]*\)"
    r"|(?<!\w)(?:annotated|ann\.?|rev\.? ?ed\.?|supp\.?)(?=\s|$)",
    re.I,
)
# Short forms people really type, mapped to the long name the patterns above know.
_SHORT = [
    (r"\b(?:tx|texas)\b\.?", "tex."),
    (r"\b(?:co|colo|colorado)\b\.?(?= (?:rev|stat|crs))", "colo."),
    (r"\b(?:ca|calif|california)\b\.?", "cal."),
    (r"\bccp\b", "cal. civ. proc. code"),
    (r"\bcpc\b(?= *\u00a7| *\d)", "cal. civ. proc. code"),
    (r"\bcpl?rc?\b(?= *\u00a7| *\d)", "tex. civ. prac. & rem. code"),
    (r"\bcrs\b", "c.r.s."),
    (r"\bcode civ(?:il)?\.? proc(?:edure)?\.?", "civ. proc. code"),
    (r"\bcode civ(?:il)?\.?(?! proc)", "civ. code"),
    (r"\bcivil code\b", "civ. code"),
    (r"\bcivil procedure code\b", "civ. proc. code"),
]


def prenorm(t: str) -> str:
    """Strip editorial noise and expand short forms so one pattern set recognizes many spellings."""
    t = _NOISE.sub(" ", _clean(t))
    t = re.sub(r"[\u2013\u2014]", "-", t)
    low = t.lower()
    for rx, rep in _SHORT:
        low = re.sub(rx, rep, low)
    return _clean(low)


def canon_key(cite: str) -> str | None:
    """Canonical provision key, or None when the citation form is not recognized. Subsections are dropped."""
    t = _clean(cite)
    m = re.search(r"\b(\d{1,2})\s*(?:u\.?\s?s\.?\s?c\.?|usc)\b\.?\s*(?:§§?|sec(?:tion|\.)?)?\s*" + _NUM, t, re.I)
    if m:
        return f"usc:{m.group(1)}/{m.group(2).rstrip('.')}"
    m = re.search(r"\b(?:i\.?r\.?c\.?|internal revenue code)\s*(?:§§?|sec(?:tion|\.)?)?\s*" + _NUM, t, re.I)
    if m:
        return f"usc:26/{m.group(1).rstrip('.')}"
    m = re.search(r"\b(\d{1,2})\s*(?:c\.?\s?f\.?\s?r\.?|cfr)\b\.?\s*(?:§§?|sec(?:tion|\.)?|part)?\s*" + _NUM, t, re.I)
    if m:
        return f"cfr:{m.group(1)}/{m.group(2).rstrip('.')}"
    low = prenorm(t)
    for rx, slug, st in _CODES:
        m = re.search("(?:" + rx + r")\s*,?\s*" + _SEC + _NUM, low)
        if m:
            return f"stat:{st}/{slug}/{m.group(1).rstrip('.')}"
    return None


def jurisdiction_of(cite: str) -> str | None:
    k = canon_key(cite)
    if k is None:
        low = cite.lower()
        return (
            "US-TX"
            if low.startswith("tex")
            else "US-CO"
            if low.startswith(("c.r.s", "colo"))
            else "US-CA"
            if low.startswith("cal")
            else None
        )
    return "US" if k.startswith(("usc:", "cfr:")) else k.split("/")[0].split(":")[1]


def aliases(cite: str) -> list[str]:
    """Spelling variants a person or another system might use for the same provision."""
    k = canon_key(cite)
    if not k:
        return [cite]
    out = {cite, cite.replace("§ ", "sec. "), cite.replace("§ ", "section ")}
    if k.startswith("usc:"):
        t, s = k[4:].split("/", 1)
        out |= {
            f"{t} USC {s}",
            f"{t} USC § {s}",
            f"{t} U.S.C. {s}",
            f"{t} U.S.C. § {s}",
            f"Title {t} U.S.C. section {s}",
        } | ({f"I.R.C. § {s}", f"IRC § {s}", f"Internal Revenue Code § {s}"} if t == "26" else set())
    elif k.startswith("cfr:"):
        t, s = k[4:].split("/", 1)
        out |= {f"{t} CFR {s}", f"{t} C.F.R. § {s}", f"{t} CFR § {s}"}
    else:
        st, slug, s = k[5:].split("/", 2)
        name = re.sub(r"\s*§.*$|\s+\d.*$", "", cite).strip()
        out |= {
            f"{USPS.get(st[3:], st)} {name.split(' ', 1)[-1]} § {s}"
            if name.lower().startswith(("tex", "cal"))
            else f"Colorado Revised Statutes § {s}",
            f"{st[3:]} {name} {s}",
        }
    return sorted(out)


def resolve(text: str, index: dict[str, str]) -> dict:
    """Resolve free text to a node id using index {canon_key: node_id}. Reports how it matched."""
    k = canon_key(text)
    if k is None:
        return {"matched": False, "reason": "unrecognized citation form"}
    if k in index:
        return {"matched": True, "key": k, "id": index[k], "method": "canonical-key"}
    return {"matched": False, "key": k, "reason": "well-formed citation, not in this graph"}
