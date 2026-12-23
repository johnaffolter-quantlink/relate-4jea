"""Codes from outside vocabularies, and what can be checked about them without a network.

A measure in a pack is a local name: `b2m`, `mspike`, `hgb`. Those names mean nothing to anyone else's
system, so each one that has a published identifier carries it. The identifiers here are LOINC, the
vocabulary FHIR uses for `Observation.code`, which makes a pack readable by anything that speaks FHIR --
HL7's mCODE profiles for oncology, a CQL library, a quality measure.

What can be verified offline is the shape, and it is worth more than it sounds. A LOINC code ends in a Mod 10
check digit, so a mistyped code is caught without asking Regenstrief anything. What cannot be verified
offline is whether the code is the *right* one for the measure, which is why each carries the page it was
read from and the day it was read, the same contract the claims ledger uses for figures.
"""

from __future__ import annotations

import re

LOINC = re.compile(r"^(\d{1,6})-(\d)$")


def check_digit(payload: str) -> int:
    """LOINC's Mod 10 check digit over the part before the hyphen.

    Doubling every second digit from the right, casting out nines, and taking what is needed to reach the
    next multiple of ten. The user's guide works the example 12345, whose check digit is 5.
    """
    total = 0
    for i, ch in enumerate(reversed(payload)):
        d = int(ch)
        if i % 2 == 0:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return (10 - total % 10) % 10


def well_formed(code: str) -> bool:
    """True when `code` is shaped like a LOINC code and its check digit agrees.

    A handful of published LOINC terms are known to carry invalid check digits, so a False here means the
    code is almost certainly mistyped, not that it certainly does not exist.
    """
    m = LOINC.match(code.strip())
    return bool(m) and check_digit(m.group(1)) == int(m.group(2))


def problems(codes: dict, measure_ids: set[str] | None = None) -> dict:
    """What is wrong with a block of codes, and how far it goes.

    Reports rather than raises. A pack with a third of its measures coded is useful; a pack with one code
    mistyped is not, and the two are different findings that should not be collapsed into one boolean.
    """
    malformed, unsourced, undated, unknown = [], [], [], []
    seen: dict[str, list[str]] = {}
    for mid, entry in (codes or {}).items():
        code = entry["code"] if isinstance(entry, dict) else str(entry)
        if not well_formed(code):
            malformed.append(f"{mid}: {code} is not a well-formed code")
        if not isinstance(entry, dict) or not entry.get("source"):
            unsourced.append(f"{mid}: {code}")
        if not isinstance(entry, dict) or not entry.get("checked"):
            undated.append(f"{mid}: {code}")
        if measure_ids is not None and mid not in measure_ids:
            unknown.append(mid)
        seen.setdefault(code, []).append(mid)
    return {
        "codes": len(codes or {}),
        "malformed": malformed,
        "without a source": unsourced,
        "without a date": undated,
        "naming no measure in the pack": unknown,
        "one code on two measures": {c: ids for c, ids in seen.items() if len(ids) > 1},
    }
