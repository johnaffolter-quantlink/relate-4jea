"""Enter what a lawyer has: a node id, a reporter citation (52 S.W.3d 171), a case name (Williams v. Lara) or a statute
citation (Tex. Tax Code § 151.052). Deterministic: rules and string normalization, no model, no fuzzy guess on cases.

resolve(conn, text)  -> {"id", "how", "candidates"}; one match, or every candidate when the text fits several.
resolve_id(conn, text) -> the one node id, or QueryError listing candidates (ambiguous) or what to try (not found).
check(conn, text)    -> one row per citation found in a brief: matched node, lost footing (interprets) / re-check (cites only) /
                        still stands.

The case matching follows explorer/door.js (doorExtract): a reporter citation first, then the case name; a statute
citation goes through align.canon_key, the same key the store indexes as Statute.canon.
"""

from __future__ import annotations

import re

from . import align
from . import queries as q

# Reporters in the committed store (S.W.3d, P.3d, Cal. App. 4th, Cal. 4th, T.C., ...) plus the common federal ones.
_REP = (
    r"S\.?\s?W\.?\s?(?:2d|3d)?|P\.\s?(?:2d|3d)?"
    r"|Cal\.\s?(?:App\.\s?)?(?:2d|3d|4th|5th)?(?:\s?(?:CJP\s)?Supp\.)?|Cal\.\s?Rptr\.\s?(?:2d|3d)?"
    r"|T\.\s?C\.|U\.\s?S\.|S\.\s?Ct\.|F\.\s?(?:2d|3d|4th)|F\.\s?Supp\.\s?(?:2d|3d)?"
)
REPORTER = re.compile(r"\b(\d{1,4})\s+(" + _REP + r")\s+(\d{1,5})\b")
# "Party v. Party": parties are runs of capitalized words, small joining words allowed inside (of, the, and, &, ex rel.).
_WORD = r"(?:[A-Z][\w.'&-]*|&|of|the|and|for|de|la|ex rel\.)"
CASE = re.compile(r"\b([A-Z][\w.'&-]*(?:\s+" + _WORD + r")*)\s+v\.?s?\.?\s+([A-Z][\w.'&-]*(?:\s+" + _WORD + r")*)")
# A statute citation anywhere in running text: a code name, an optional section sign, a section number.
_CODE_RX = "|".join(rx for rx, _, _ in align._CODES)
STATUTE = re.compile(
    r"(?:\b(?:" + _CODE_RX + r")|\b\d{1,2}\s*u\.?\s?s\.?\s?c\.?|\b\d{1,2}\s*c\.?\s?f\.?\s?r\.?)"
    r"\s*,?\s*(?:ann(?:otated)?\.?\s*)?(?:\([^)]{0,30}\)\s*)?(?:§§?|sec(?:tion|\.)?s?)?\s*[0-9][0-9A-Za-z.\-]*[0-9A-Za-z]",
    re.I,
)
_OPINION_CITE = re.compile(r",\s*(\d{1,4})\s+(.+?)\s+(\d{1,5})\s*\((\d{4})\)\s*$")


_LEAD = {
    "in",
    "see",
    "cf",
    "but",
    "under",
    "and",
    "also",
    "accord",
    "compare",
    "with",
    "as",
    "unlike",
    "like",
    "citing",
}
_TAIL = {"of", "the", "and", "for", "de", "la", "&"}


def case_parts(m):
    """(left party, right party, the name as cited) with lead-in words (See, In, Cf.) and trailing joiners trimmed."""
    left, right = m.group(1).split(), m.group(2).split()
    while len(left) > 1 and left[0].lower().rstrip(".,") in _LEAD:
        left.pop(0)
    while len(right) > 1 and right[-1].lower() in _TAIL:
        right.pop()
    return " ".join(left), " ".join(right), f"{' '.join(left)} v. {' '.join(right)}"


def rep_key(vol, rep, page) -> str:
    """52 S.W.3d 171 and 52 SW3d 171 and 52 S. W. 3d 171 share one key."""
    return f"{int(vol)}|{re.sub(r'[^a-z0-9]', '', rep.lower())}|{int(page)}"


def norm_name(t: str) -> str:
    t = t.lower().replace("&", " and ")
    t = re.sub(r"\bvs?\b\.?", " v ", t)
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", t)).strip()


def _opinions(conn):
    """Every decision with its reporter key and case name (654 in the committed store: read once per call)."""
    out = []
    for r in q.run(conn, "MATCH (o:Opinion) RETURN o.id AS id, o.text AS text ORDER BY id", limit=10**6)["rows"]:
        t = r["text"] or ""
        m = _OPINION_CITE.search(t)
        name = t[: m.start()] if m else t
        out.append(
            {"id": r["id"], "text": t, "key": rep_key(*m.group(1, 2, 3)) if m else None, "name": norm_name(name)}
        )
    return out


def _cand(rows):
    return [{"id": r["id"], "text": r["text"]} for r in rows]


def _by_reporter(ops, m):
    k = rep_key(*m.group(1, 2, 3))
    return [o for o in ops if o["key"] == k]


def _by_name(ops, left, right):
    """Exact case name first; else door.js's rule: the last word before 'v.' and the first word after it both appear."""
    want = norm_name(f"{left} v. {right}")
    exact = [o for o in ops if o["name"] == want]
    if exact:
        return exact
    lw, rw = norm_name(left).split()[-1:], norm_name(right).split()[:1]
    if not lw or not rw:
        return []
    a, b = f" {lw[0]} v ", f" {rw[0]} "
    return [o for o in ops if a in f" {o['name']} " and b in f" {o['name'].split(' v ', 1)[-1]} "]


def _statute(conn, text):
    k = align.canon_key(text)
    if not k:
        return []
    return q.run(conn, "MATCH (s:Statute {canon: $k}) RETURN s.id AS id, s.text AS text ORDER BY id", {"k": k}, 10)[
        "rows"
    ]


def resolve(conn, text: str, ops=None) -> dict:
    """One node for what a person typed, or every candidate. how: id | reporter | case-name | statute."""
    t = (text or "").strip()
    if not t:
        return {"id": None, "how": None, "candidates": []}
    if q._exists(conn, t):
        return {"id": t, "how": "id", "candidates": []}
    ops = ops if ops is not None else _opinions(conn)
    for how, rows in (
        ("reporter", _by_reporter(ops, m) if (m := REPORTER.search(t)) else []),
        ("case-name", _by_name(ops, *case_parts(m)[:2]) if (m := CASE.search(t)) else []),
        ("statute", _statute(conn, t)),
    ):
        if len(rows) == 1:
            return {"id": rows[0]["id"], "how": how, "candidates": []}
        if rows:
            return {"id": None, "how": how, "candidates": _cand(rows)[:10]}
    return {"id": None, "how": None, "candidates": []}


NOT_FOUND_HINT = (
    "pass a reporter citation (18 P.3d 1277), a case name (Dept. of Revenue v. Cray), a statute citation "
    "(C.R.S. 39-26-114) or an id (opinion:cap:11128710)"
)


def suggest(ops, text: str, n: int = 5) -> list[dict]:
    """Decisions whose name holds every word typed, each word corrected to the closest name word (difflib, ratio 0.8).
    Only suggested, never resolved: 'Cray Computer' or 'Cray Computr' lists Dept. of Revenue v. Cray to pick."""
    import difflib

    words = [w for w in norm_name(text).split() if len(w) >= 3 and not w.isdigit()]
    if not words:
        return []
    vocab = sorted({w for o in ops for w in o["name"].split()})
    fixed = []
    for w in words:
        if w not in vocab:
            close = difflib.get_close_matches(w, vocab, 1, 0.8)
            if not close:
                return []
            w = close[0]
        fixed.append(w)
    hits = [o for o in ops if all(w in o["name"].split() for w in fixed)]
    return _cand(hits)[:n] if len(hits) <= 2 * n else []


def resolve_id(conn, text: str) -> str:
    r = resolve(conn, text)
    if r["id"]:
        return r["id"]
    if r["candidates"]:
        e = q.QueryError(
            f"{text!r} matches {len(r['candidates'])} items",
            "add the reporter citation or pass one id: "
            + "; ".join(f"{c['id']} ({c['text']})" for c in r["candidates"]),
        )
        e.candidates = r["candidates"]
        raise e
    near = suggest(_opinions(conn), text)
    if near:
        e = q.QueryError(
            f"nothing in the graph matches {text!r} exactly",
            "did you mean: " + "; ".join(f"{c['text']} (pass {c['id']})" for c in near),
        )
        e.candidates = near
        raise e
    raise q.QueryError(f"nothing in the graph matches {text!r}", NOT_FOUND_HINT)


# ---- sovctx check: every citation in a brief, one row each ----

FIRST_CHANGE = (
    "MATCH (a {id: $a})<-[x:OUTDATES]-(e:Event)-[:AMENDS]->(b) WHERE b.id IN $b "
    "RETURN coalesce(e.start_d, e.at) AS on, x.lag_days AS lag ORDER BY x.lag_days LIMIT 1"
)
READS = "MATCH (a {id: $a})-[r:RESTS_ON]->(:Statute) RETURN max(CASE WHEN r.interprets THEN 1 ELSE 0 END) AS i, count(r) AS n"


def _spans(text):
    """(start, end, kind, match) for each citation, left to right. A case name right before its reporter citation is one row."""
    found = [(m.start(), m.end(), "reporter", m) for m in REPORTER.finditer(text)]
    found += [(m.start(), m.end(), "statute", m) for m in STATUTE.finditer(text)]
    for m in CASE.finditer(text):
        tail = text[m.end() : m.end() + 40]
        r = REPORTER.search(tail)  # 'Combs v. Chapal Zenray, Inc., 357 S.W.3d 751': the citation row covers the name
        if r and not re.search(r"[;()]|\bv\.", tail[: r.start()]):
            continue
        found.append((m.start(), m.end(), "case-name", m))
    found.sort(key=lambda f: (f[0], -f[1]))
    out, end = [], -1
    for f in found:
        if f[0] >= end:
            out.append(f)
            end = f[1]
    return out


def _opinion_row(conn, nid):
    from . import reason as R

    ds = [d for d in R.derive(conn) if d["subject"] == nid and d["rule"].startswith("R1")]
    if ds:
        reads = "interprets" if any(d.get("reads") == "interprets" for d in ds) else "cites"
        sup = sorted({d["support"] for d in ds})
        first = q.run(conn, FIRST_CHANGE, {"a": nid, "b": sup}, 1)["rows"]
        # a whole section repealed after the decision: the date of the repeal (the latest one if several)
        rep = [p.get("on") or "" for d in ds for p in d.get("premises") or [] if p.get("repeal") == "section"]
        rd = R.reading(True, reads)  # 'lost-footing', or 're-check' when the decision only cites the amended statute
        return {
            "status": "lost footing" if rd == "lost-footing" else "re-check",
            "reading": rd,
            "flagged": True,
            "verdict": R.verdict_text(True, reads),  # the same words `sovctx why` prints
            "reads": reads,
            "changed_on": str(first[0]["on"])[:10] if first else "",
            "lag_days": first[0]["lag"]
            if first
            else min((d["lag_days"] for d in ds if d["lag_days"] is not None), default=None),
            "repealed_on": max(rep) if rep else "",
            "rests_on": sup,
        }
    r = q.run(conn, READS, {"a": nid}, 1)["rows"]
    reads = ("interprets" if r[0]["i"] else "cites") if r and r[0]["n"] else ""
    return {
        "status": "still stands",
        "reading": None,
        "flagged": False,
        "verdict": "still stands",
        "reads": reads,
        "changed_on": "",
        "lag_days": None,
        "repealed_on": "",
        "rests_on": [],
    }


def _statute_row(conn, nid):
    evs = q.run(
        conn,
        "MATCH (e:Event)-[:AMENDS]->(s {id: $i}) RETURN toString(e.start_d) AS on, e.evidence AS ev ORDER BY on",
        {"i": nid},
        500,
    )["rows"]
    st = "amended" if evs else "no change on file"
    rep = [str(e["on"])[:10] for e in evs if q.repeal_kind(e["ev"]) == "section"]
    last = str(evs[-1]["on"])[:10] if evs else ""
    return {
        "status": st,
        "reading": None,  # a statute is not flagged itself; `sovctx why` on it lists the flagged decisions resting on it
        "flagged": False,
        # the status counts it as amended; a person reads "repealed" when its latest change on file repeals the section
        "verdict": "repealed" if rep and rep[-1] == last else st,
        "reads": "",
        "changed_on": last,
        "lag_days": None,
        "repealed_on": rep[-1] if rep else "",
        "rests_on": [],
    }


def check(conn, text: str) -> dict:
    """Every reporter citation, statute citation and case name in a brief, resolved and checked. Read-only."""
    ops = _opinions(conn)
    rows = []
    for _, _, kind, m in _spans(text):
        cite = case_parts(m)[2] if kind == "case-name" else re.sub(r"\s+", " ", m.group(0)).strip()
        hits = (
            _by_reporter(ops, m)
            if kind == "reporter"
            else _by_name(ops, *case_parts(m)[:2])
            if kind == "case-name"
            else _statute(conn, cite)
        )
        row = {"citation": cite, "kind": kind, "node": None, "text": ""}
        if len(hits) == 1:
            nid = hits[0]["id"]
            row |= {"node": nid, "text": hits[0]["text"]}
            row |= _statute_row(conn, nid) if kind == "statute" else _opinion_row(conn, nid)
        elif hits:
            row |= {
                "status": "several matches",
                "reading": None,
                "flagged": False,
                "verdict": "several matches",
                "reads": "",
                "changed_on": "",
                "lag_days": None,
                "repealed_on": "",
                "candidates": _cand(hits)[:5],
            }
        else:
            row |= {
                "status": "not in the graph",
                "reading": None,
                "flagged": False,
                "verdict": "not in the graph",
                "reads": "",
                "changed_on": "",
                "lag_days": None,
                "repealed_on": "",
            }
        rows.append(row)
    seen, uniq = set(), []
    for r in rows:  # the same authority cited twice is one row
        k = r["node"] or r["citation"].lower()
        if k not in seen:
            seen.add(k)
            uniq.append(r)
    n = {
        s: sum(1 for r in uniq if r["status"] == s)
        for s in ("lost footing", "re-check", "still stands", "not in the graph", "several matches")
    }
    return {
        "citations": len(uniq),
        "decisions": len(uniq) - sum(1 for r in uniq if r["kind"] == "statute"),
        "flagged": n["lost footing"] + n["re-check"],
        # reading 'lost-footing': the decision interprets a statute amended after it; 're-check': it only cites one
        "lost_footing": n["lost footing"],
        "re_check": n["re-check"],
        "still_stands": n["still stands"],
        "not_in_graph": n["not in the graph"],
        "several_matches": n["several matches"],
        "statutes": sum(1 for r in uniq if r["kind"] == "statute"),
        "rows": uniq,
        "say": "Lost footing: a statute the decision interprets was amended after it; re-read it before you rely on it. "
        "Re-check: the decision only cites a statute amended after it; confirm the part it relies on did not change. "
        "Still stands: no change on file after the decision, which is not proof it is good law. "
        "For a statute, changed on is its latest amendment on file. Repealed: for a decision, the date a statute it rests on "
        "was repealed in full after it; for a statute, the date it was repealed in full. This graph does not show whether "
        "a repealed section was re-enacted elsewhere.",
    }


def check_text(out) -> str:
    """The check as a table a person can scan, interpreting losses first."""
    rank = {"lost footing": 0, "re-check": 1, "several matches": 2, "not in the graph": 3, "still stands": 5}
    rows = sorted(
        out["rows"],
        key=lambda r: (rank.get(r["status"], 4), r.get("reads") != "interprets", r["citation"]),
    )
    cols = ["citation", "matched", "status", "reads", "changed on", "lag days", "repealed"]
    cells = [
        [
            r["citation"],
            r["node"] or ("; ".join(c["id"] for c in r.get("candidates", [])) or "-"),
            r.get("verdict") or r["status"],
            r.get("reads") or "",
            r.get("changed_on") or "",
            "" if r.get("lag_days") is None else str(r["lag_days"]),
            r.get("repealed_on") or "",
        ]
        for r in rows
    ]
    cells = [[c if len(c) <= 44 else c[:43] + "…" for c in row] for row in cells]
    amended = sum(1 for r in out["rows"] if r["kind"] == "statute" and r["status"] == "amended")
    lines = [
        f"{out['citations']} citation(s): {out['decisions']} decision(s) and {out['statutes']} statute(s). "
        f"Decisions: {out['lost_footing']} lost footing (it interprets a statute amended after it), "
        f"{out['re_check']} to re-check (it only cites one), {out['still_stands']} still standing, "
        f"{out['not_in_graph']} not in the graph, {out['several_matches']} with several matches. "
        f"Statutes: {amended} with amendments on file"
    ]
    st_rep = sum(1 for r in out["rows"] if r["kind"] == "statute" and r.get("verdict") == "repealed")
    dec_rep = sum(1 for r in out["rows"] if r["kind"] != "statute" and r.get("repealed_on"))
    lines[0] += f", {st_rep} of them repealed in full." if st_rep else "."
    if dec_rep:
        lines[0] += f" {dec_rep} decision(s) rest on a section repealed in full after them: see the repealed column."
    if cells:
        w = [max(len(c), *(len(row[i]) for row in cells)) for i, c in enumerate(cols)]
        lines.append("  ".join(c.ljust(n) for c, n in zip(cols, w)).rstrip())
        lines += ["  ".join(v.ljust(n) for v, n in zip(row, w)).rstrip() for row in cells]
    lines.append(out["say"])
    if out["several_matches"]:
        lines.append("Several matches: add the reporter citation, or pass one of the ids listed to sovctx why.")
    lines.append("Proof for one: sovctx why <citation or id>    All fields: --mode json")
    return "\n".join(lines)
