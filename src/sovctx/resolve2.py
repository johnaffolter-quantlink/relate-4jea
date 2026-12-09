"""Typo-tolerant citation matching inside the database (Relate cookbook: entity-resolution).

align.canon_key recognizes known spellings by rule; this is the fallback for what the rules miss ("Texs Tax Cod 151.052").
Blocking: only provisions with an alias ending in the same section number are scored (1161 never blocks onto 1161.1). Score: Dice similarity over character bigrams,
computed in Cypher list comprehensions, no fuzzy library. Bands: match >= 0.85, review 0.6 to 0.85 (a person decides), below 0.6 dropped.
Never merges: it returns candidates with evidence, and the caller decides.
"""

from __future__ import annotations

import re

from .queries import QueryError, run

MATCH_AT, REVIEW_AT = 0.85, 0.6
_NUM = re.compile(r"(\d[\d.\-]*\d[a-z]?|\d[a-z]?)\s*(?:\([^)]*\))*\s*$", re.I)

CYPHER = (
    "MATCH (s:Statute) WHERE any(x IN s.aliases WHERE x ENDS WITH (' ' + $num)) "
    "UNWIND s.aliases AS a WITH s, a, string.regexReplace(toLower(a), '[^a-z0-9]', '') AS n "
    "WITH s, a, reduce(acc = [], i IN range(0, size(n) - 2) | CASE WHEN substring(n, i, 2) IN acc THEN acc ELSE acc + [substring(n, i, 2)] END) AS ab "
    "WITH s, a, 2.0 * size([g IN ab WHERE g IN $qb]) / (size(ab) + size($qb)) AS dice "
    "WITH s, max(dice) AS dice, collect(a)[0] AS alias "
    "RETURN s.id AS id, s.text AS text, round(dice * 1000) / 1000.0 AS dice ORDER BY dice DESC, id LIMIT $k"
)


def _bigrams(t):
    n = re.sub(r"[^a-z0-9]", "", t.lower())
    return list(dict.fromkeys(n[i : i + 2] for i in range(len(n) - 1)))  # set of bigrams: Dice stays in [0, 1]


def resolve_fuzzy(conn, text, k=5):
    m = _NUM.search((text or "").strip())
    if not m:
        raise QueryError("no section number in the citation", "include the section, e.g. 'Texs Tax Cod 151.052'")
    rows = run(conn, CYPHER, {"num": m.group(1), "qb": _bigrams(text), "k": int(k)}, k)["rows"]
    for r in rows:
        r["band"] = "match" if r["dice"] >= MATCH_AT else "review" if r["dice"] >= REVIEW_AT else "drop"
    keep = [r for r in rows if r["band"] != "drop"]
    return {"query": text, "section": m.group(1), "candidates": keep, "auto_merge": False}
