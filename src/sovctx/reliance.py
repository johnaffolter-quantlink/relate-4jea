"""Reliance receipts: "what did I rely on, and is it still true?" in three plain steps.

receipt  freeze what one item rests on, with each support's last known change and a content hash.
recheck  compare a saved receipt with today's graph: same, changed, or tampered.
relied   paste a citation, get one verdict and who rests on it.
steady   items whose supports show no flag, for the other half of the picture (absence of a signal is not proof).

Reliance and risk signals only. Nothing here is advice; every receipt carries its domain disclaimer.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json

from . import queries as q
from . import reason as R
from . import resolve2

SCHEMA = "sovctx-receipt/0.1"
DISCLAIMER = {
    "law": "Not legal advice. A signal to re-read the source, not a legal conclusion.",
    "finance": "Not investment, tax or accounting advice. A signal to re-read the source.",
    "health": "Not medical advice. A signal to re-read the source.",
}
SUPPORTS = (
    "MATCH (a {id: $i})-[r:RESTS_ON]->(b) OPTIONAL MATCH (e:Event)-[:AMENDS]->(b) "
    "RETURN b.id AS id, coalesce(b.text, b.id) AS text, count(e) AS changes, max(e.start_d) AS last_change"
)


def _day(v) -> str | None:
    return None if v is None else str(v)[:10]


def _hash(body: dict) -> str:
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _status(flags: list) -> str:
    return "check-first" if flags else "no-signal"


def _sentence(text: str, status: str, supports: list, strength: float) -> str:
    if status == "no-signal":
        return f"No change found in the sources we hold for what this rests on ({len(supports)} item(s)). That is not proof it is current."
    recent = max((s["last_change"] for s in supports if s["last_change"]), default=None)
    when = f" Latest change on file: {recent}." if recent else ""
    return f"Something this rests on may have changed after you relied on it (signal {strength:.2f} of 1).{when} Re-read the source before you reuse it."


def _statute_sentence(st: dict) -> str:
    """A statute's receipt: its own history, a repeal first, and how many flagged decisions rest on it."""
    n, flagged = st["amendments"], st.get("flagged") or 0
    rests = f" {flagged} flagged decision(s) rest on it: sovctx why on this statute lists them." if flagged else ""
    if st.get("repealed_on"):
        return (
            f"Repealed in full on {st['repealed_on']} ({n} amendment(s) on file). This graph does not show whether it "
            f"was re-enacted elsewhere.{rests}"
        )
    return f"{n} amendment(s) on file, latest {st['latest_change']}. Re-read the current text before you rely on it.{rests}"


def receipt(conn, id_: str, today: str | None = None, note: str = "") -> dict:
    """Freeze one item. `today` is injectable so tests and replays are deterministic."""
    ex = R.explain(conn, id_)
    node = ex["node"]
    supports = [
        {"id": r["id"], "text": r["text"], "changes": r["changes"], "last_change": _day(r["last_change"])}
        for r in q.run(conn, SUPPORTS, {"i": id_})["rows"]
    ]
    if not supports:  # a provision rests on nothing: its own amendment history is what you rely on
        own = q.run(
            conn,
            "MATCH (b {id: $i}) OPTIONAL MATCH (e:Event)-[:AMENDS]->(b) "
            "RETURN b.id AS id, coalesce(b.text, b.id) AS text, count(e) AS changes, max(e.start_d) AS last_change",
            {"i": id_},
        )["rows"]
        supports = [
            {"id": r["id"], "text": r["text"], "changes": r["changes"], "last_change": _day(r["last_change"])}
            for r in own
        ]
    supports.sort(key=lambda s: s["id"])
    st = ex.get("statute") or {}
    # a statute repealed in full is not flagged by a rule, but it is the first thing to check before relying on it
    status = "check-first" if st.get("repealed_on") else _status(ex["derivations"])
    body = {
        "schema": SCHEMA,
        "as_of": today or dt.date.today().isoformat(),
        "item": {"id": id_, "text": node["text"], "domain": node.get("domain")},
        "status": status,
        # what a person reads: lost footing, or a re-check when the decision only cites the amended statute
        "verdict": ex.get("verdict_text") or R.verdict_text(bool(ex["derivations"]), ex.get("reads")),
        # 'lost-footing' or 're-check' (the same key as why, check, MCP and the page); None when no rule fires
        "reading": ex.get("reading"),
        "strength": ex["strength"],
        "supports": supports,
        "rules": sorted({d["rule"] for d in ex["derivations"]}),
        "say": _statute_sentence(st)
        if st.get("amendments")
        else _sentence(node["text"], status, supports, ex["strength"]),
        "note": note,
        "disclaimer": DISCLAIMER.get(node.get("domain") or "", "A signal to re-read the source, not advice."),
    }
    return {**body, "hash": _hash(body)}


def verify(rec: dict) -> bool:
    body = {k: v for k, v in rec.items() if k != "hash"}
    return rec.get("schema") == SCHEMA and rec.get("hash") == _hash(body)


def recheck(conn, rec: dict, today: str | None = None) -> dict:
    """Is what you relied on still true? Verdict: tampered | missing | changed | same."""
    if not verify(rec):
        return {"verdict": "tampered", "say": "This receipt does not match its hash. Do not trust it.", "diff": []}
    try:
        now = receipt(conn, rec["item"]["id"], today)
    except q.QueryError:
        return {"verdict": "missing", "say": "The item is no longer in the graph.", "diff": []}
    then = {s["id"]: s for s in rec["supports"]}
    diff = []
    for s in now["supports"]:
        old = then.get(s["id"])
        if old is None:
            diff.append({"support": s["id"], "what": "added", "now": s["last_change"]})
        elif (s["last_change"] or "") > (old["last_change"] or "") or s["changes"] > old["changes"]:
            diff.append({"support": s["id"], "what": "changed", "was": old["last_change"], "now": s["last_change"]})
    diff += [{"support": i, "what": "removed"} for i in then if i not in {s["id"] for s in now["supports"]}]
    if rec["status"] != now["status"]:
        diff.append({"support": None, "what": "status", "was": rec["status"], "now": now["status"]})
    verdict = "changed" if diff else "same"
    say = (
        "Nothing new on file since your receipt."
        if verdict == "same"
        else f"{len(diff)} change(s) since {rec['as_of']}. Re-read the source before you reuse this."
    )
    return {"verdict": verdict, "say": say, "diff": diff, "receipt_as_of": rec["as_of"], "now": now}


def steady(conn, domain: str | None = None, limit: int = 20) -> dict:
    """Items with no flag on any support, newest-changed supports first. Absence of a signal is not proof."""
    flagged = {d["subject"] for d in R.derive(conn, domain)}
    dom = "AND a.domain = $d" if domain else ""
    rows = q.run(
        conn,
        f"MATCH (a)-[:RESTS_ON]->(b) WHERE a.id IS NOT NULL {dom} "
        "OPTIONAL MATCH (e:Event)-[:AMENDS]->(b) "
        "RETURN a.id AS id, a.domain AS domain, coalesce(a.text, a.id) AS text, count(DISTINCT b) AS supports, max(e.start_d) AS last_change",
        {"d": domain} if domain else {},
        10**6,
    )["rows"]
    keep = [
        {**r, "last_change": _day(r["last_change"])}
        for r in rows
        if r["id"] not in flagged and r["domain"] != "assurance"
    ]
    keep.sort(key=lambda r: r["last_change"] or "")
    return {
        "domain": domain,
        "count": len(keep),
        "items": keep[:limit],
        "say": "No flag found. That means the sources we hold show nothing new, not that the item is current.",
    }


def relied(conn, citation: str, today: str | None = None) -> dict:
    """Paste a citation (typos allowed). Verdict: not-found | pick-one | changed-recently | no-change-on-file."""
    cands = resolve2.resolve_fuzzy(conn, citation, 3)["candidates"]
    if not cands or cands[0]["band"] != "match":
        return {
            "verdict": "pick-one" if cands else "not-found",
            "candidates": cands,
            "say": "Pick the right one and ask again." if cands else "No close match. Check the section number.",
        }
    sid = cands[0]["id"]
    ev = q.run(
        conn,
        "MATCH (s {id: $i}) OPTIONAL MATCH (e:Event)-[:AMENDS]->(s) RETURN count(e) AS changes, max(e.start_d) AS last_change",
        {"i": sid},
    )["rows"][0]
    deps = q.run(conn, "MATCH (a)-[:RESTS_ON]->(s {id: $i}) RETURN a.id AS id, a.domain AS domain", {"i": sid}, 10**6)[
        "rows"
    ]
    flagged = {d["subject"] for d in R.derive(conn)} & {d["id"] for d in deps}
    last = _day(ev["last_change"])
    window = (dt.date.fromisoformat(today) if today else dt.date.today()) - dt.timedelta(days=730)
    recent = bool(last) and dt.date.fromisoformat(last) >= window
    verdict = "changed-recently" if recent else "no-change-on-file"
    return {
        "verdict": verdict,
        "item": sid,
        "changes": ev["changes"],
        "last_change": last,
        "rests_on_it": len(deps),
        "flagged_among_them": len(flagged),
        "say": (
            f"Changed {ev['changes']} time(s); latest {last}. {len(deps)} item(s) here rest on it. Re-read the current text."
            if recent
            else f"No change in the last two years on file. {len(deps)} item(s) here rest on it. Not proof it is current."
        ),
        "disclaimer": "A signal to re-read the source. Not legal, tax, accounting or medical advice.",
    }
