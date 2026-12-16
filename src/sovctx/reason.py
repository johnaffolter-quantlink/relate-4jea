"""Rule reasoner with proofs, review memory for agents, and a consistency audit.

Derived conclusions are computed on read from graph facts (never stored), each with the rule that produced it, its premises and a
strength in [0, 1]. Human or agent verdicts are stored as Disposition nodes (the graph is the shared memory); dispositions change the
agenda, never the underlying facts. Parameters come from improve/params.json when the self-improvement loop has accepted a change.

Rules (R = rule id):
  R1 stale-support   x RESTS_ON y with stale=true                       -> x has lost footing
  R2 inherited       x RESTS_ON* z, z lost footing by R1/R3 (QPP, 1..4)  -> x at risk, strength decays per hop
  R3 review-window   x RESTS_ON y with review=true                      -> x needs review (weaker than R1)
  R4 same-authority  statutes ALIGNED_TO one Authority                   -> one provision (reported, used by explain)
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

from . import queries as q

ROOT = Path(__file__).resolve().parents[2]
PARAMS_FILE = ROOT / "improve" / "params.json"
DEFAULTS = {
    "w_corpus": 1.0,
    "w_decision": 0.6,
    "w_review": 0.5,
    "decay": 0.7,
    "old_lag_days": 3650,
    "old_lag_factor": 0.8,
    "threshold": 0.0,
}
VERDICTS = ("confirmed", "dismissed", "needs-info")
# RESTS_ON.interprets on a decision's edge to a statute: the court construed the provision, or only cited it.
READS = {True: "interprets", False: "cites"}
CITES_ONLY = "re-check: cites the amended statute only"


def _event_premise(e, fired):
    out = {
        "event": e["ev"],
        "source": e["src"],
        "lag_days": e["lag"],
        "on": (e.get("at") or "")[:10] or None,
        "fired": fired,
    }
    rp = _repeal(e.get("txt"))
    if rp:
        out["repeal"] = rp
    return out


def verdict_text(flagged, reads=None, window=False):
    """The verdict a person reads. A flag on a decision that only cites the amended statute is a re-check, not lost
    footing; strengths and counts are the same either way (display only). window: only R3 fired (a review window)."""
    if not flagged:
        return "no rule fires"
    if window:
        return "in a review window"
    return CITES_ONLY if reads == "cites" else "lost footing"


def reading(flagged, reads=None, window=False):
    """The reading of a flag, as one key that why, check, receipt, MCP and the page share: 'lost-footing' (it
    interprets the amended statute, or the flag is not on a decision), 're-check' (a decision that only cites it),
    'review-window' (only R3 fired: a change near the item's date, finance), or None when no rule fires. `verdict`
    stays the rule outcome ('lost-footing' whenever a rule fires)."""
    if not flagged:
        return None
    if window:
        return "review-window"
    return "re-check" if reads == "cites" else "lost-footing"


def _window(ds):
    """True when every derivation is an R3 review window, or R2 inherited from one (nothing stale)."""

    def win(d):
        rule = str(d.get("rule", ""))
        base = next((p.get("derived") for p in d.get("premises") or [] if p.get("derived")), "")
        return rule.startswith("R3") or (rule.startswith("R2") and str(base).startswith("R3:"))

    return bool(ds) and all(win(d) for d in ds)


_repeal = q.repeal_kind  # 'section', 'part' or None, from an amendment's evidence text


def reads_rank(d):
    """Sort key: a decision that interprets the amended statute before one that only cites it, then everything else."""
    return {"interprets": 0, "cites": 1}.get(d.get("reads"), 2)


def params():
    p = dict(DEFAULTS)
    if PARAMS_FILE.exists():
        p.update(json.loads(PARAMS_FILE.read_text()).get("params", {}))
    return p


def _strength(basis, lag, p):
    s = p["w_corpus"] if basis == "corpus-history" else p["w_decision"] if basis == "decision-data" else p["w_decision"]
    return round(s * (p["old_lag_factor"] if lag is not None and lag > p["old_lag_days"] else 1.0), 4)


def derive(conn, domain=None, prm=None, limit=10**6):
    """Graph read + scoring. See derive_from for scoring alone."""
    return derive_from(_collect(conn, domain, limit), prm or params(), domain)


def _collect(conn, domain, limit):
    """All R1..R3 derivations. Each: id, rule, subject, text, domain, strength, basis, lag_days, premises[], hops."""
    p = DEFAULTS
    dom = "AND a.domain = $d" if domain else ""
    pr = {"d": domain} if domain else {}
    out = {}
    rows = q.run(
        conn,
        f"MATCH (a)-[r:RESTS_ON {{stale: true}}]->(b) WHERE true {dom} "
        "OPTIONAL MATCH (e:Event)-[:AMENDS]->(b) OPTIONAL MATCH (e)-[x:OUTDATES]->(a) "
        "WITH a, b, r, collect({src: e.source, lag: x.lag_days, ev: e.id, at: toString(coalesce(e.start_d, e.at)), txt: e.evidence}) AS evs "
        "RETURN a.id AS id, a.domain AS domain, labels(a)[0] AS label, coalesce(a.text, a.id) AS text, b.id AS support, "
        "r.stale_reason AS why, r.interprets AS interprets, evs",
        pr,
        limit,
    )["rows"]
    for r in rows:
        evs = sorted(
            (e for e in r["evs"] if e.get("ev") and e.get("lag") is not None), key=lambda e: (e["lag"], e["ev"])
        )
        before = sum(1 for e in r["evs"] if e.get("ev") and e.get("lag") is None)  # on or before the dependent's date
        best = max(evs, key=lambda e: 1 if e["src"] == "corpus-history" else 0) if evs else {}
        basis = best.get("src") or "recorded-flag"
        lag = min((e["lag"] for e in evs if e.get("lag") is not None), default=None)
        s = _strength(basis, lag, p)
        # the events that fired the rule come first: the first change after the dependent (sets lag) and the one that sets
        # the evidence basis; then every other change after the dependent, nearest first. None after it is collapsed: a
        # later amendment or a repeal is what a reader most needs to see.
        fired = [e for e in evs if e["lag"] == lag] + ([best] if best and best["lag"] != lag else [])
        shown = fired + [e for e in evs if e not in fired]
        did = f"R1:{r['id']}:{r['support']}"
        out[did] = {
            "id": did,
            "rule": "R1 stale-support",
            "subject": r["id"],
            "label": r["label"],
            "domain": r["domain"],
            "text": r["text"],
            "strength": s,
            "basis": basis,
            "lag_days": lag,
            "hops": 0,
            "support": r["support"],
            "reads": READS.get(r["interprets"]) if r["label"] == "Opinion" else None,
            "premises": [{"edge": f"{r['id']} -RESTS_ON-> {r['support']}", "stale": True, "reason": r["why"]}]
            + [_event_premise(e, e in fired) for e in shown],
            "events_total": len(evs),
            "events_before": before,
        }
    rv = q.run(
        conn,
        f"MATCH (a)-[r:RESTS_ON {{review: true}}]->(b) WHERE true {dom} RETURN a.id AS id, a.domain AS domain, labels(a)[0] AS label, coalesce(a.text, a.id) AS text, b.id AS support, r.review_reason AS why",
        pr,
        limit,
    )["rows"]
    for r in rv:
        did = f"R3:{r['id']}:{r['support']}"
        out[did] = {
            "id": did,
            "rule": "R3 review-window",
            "subject": r["id"],
            "label": r["label"],
            "domain": r["domain"],
            "text": r["text"],
            "strength": round(p["w_review"], 4),
            "basis": "amendment-window",
            "lag_days": None,
            "hops": 0,
            "support": r["support"],
            "premises": [{"edge": f"{r['id']} -RESTS_ON-> {r['support']}", "review": True, "reason": r["why"]}],
        }
    seeds = {d["subject"]: d for d in out.values()}
    inh = (
        q.run(
            conn,
            "MATCH (x) (()-[r:RESTS_ON]->()){1,4} (z) WHERE z.id IN $z AND x.id <> z.id RETURN x.id AS id, x.domain AS domain, labels(x)[0] AS label, coalesce(x.text, x.id) AS text, z.id AS via, min(size(r)) AS hops",
            {"z": list(seeds)},
            limit,
        )["rows"]
        if seeds
        else []
    )
    for r in inh:
        if domain and r["domain"] != domain:
            continue
        base = seeds[r["via"]]
        did = f"R2:{r['id']}:{r['via']}"
        out[did] = {
            "id": did,
            "rule": "R2 inherited",
            "subject": r["id"],
            "label": r["label"],
            "domain": r["domain"],
            "text": r["text"],
            "strength": round(base["strength"] * p["decay"] ** r["hops"], 4),
            "basis": base["basis"],
            "lag_days": base["lag_days"],
            "hops": r["hops"],
            "support": base.get("support"),
            "premises": [{"derived": base["id"]}, {"path": f"{r['id']} -RESTS_ON*{r['hops']}-> {r['via']}"}],
        }
    return list(out.values())


def derive_from(items, prm, domain=None):
    """Re-score collected derivations under parameters prm (strength depends on basis, lag and hops only)."""
    res = []
    by = {d["id"]: d for d in items}
    for d in sorted(items, key=lambda d: d["hops"]):
        d = dict(d)
        if d["rule"].startswith("R3"):
            d["strength"] = round(prm["w_review"], 4)
        elif d["rule"].startswith("R1"):
            d["strength"] = _strength(d["basis"], d["lag_days"], prm)
        else:
            base = by[d["premises"][0]["derived"]]
            d["strength"] = (
                round(base["strength_now"] * prm["decay"] ** d["hops"], 4) if "strength_now" in base else d["strength"]
            )
        d["strength_now"] = d["strength"]
        by[d["id"]]["strength_now"] = d["strength"]
        if d["strength"] >= prm["threshold"]:
            res.append(d)
    return res


def _dispositions(conn, target=None):
    w = "WHERE t.id = $t" if target else ""
    return q.run(
        conn,
        f"MATCH (d:Disposition)-[:DISPOSES]->(t) {w} RETURN d.id AS id, t.id AS target, d.verdict AS verdict, d.reason AS reason, d.author AS author, d.at AS at, d.derivation AS derivation ORDER BY d.at",
        {"t": target} if target else {},
        10**6,
    )["rows"]


def review(conn, target, verdict, reason, author="agent", derivation=None):
    """Record a verdict on a flagged node. Memory for agents: later agendas skip confirmed/dismissed items and show the reason."""
    if verdict not in VERDICTS:
        raise q.QueryError(f"verdict must be one of {VERDICTS}", "pass confirmed, dismissed or needs-info")
    if not reason or not reason.strip():
        raise q.QueryError("a reason is required", "say why, in one sentence; reasons are the audit trail")
    q.require(conn, target)
    now = dt.datetime.now(dt.timezone.utc)
    did = f"disp:{now.strftime('%Y%m%dT%H%M%S%f')}"
    conn.execute(
        "MATCH (t {id: $t}) CREATE (d:Disposition {id: $i, verdict: $v, reason: $r, author: $a, at: $at, derivation: $dv})-[:DISPOSES]->(t)",
        {"t": target, "i": did, "v": verdict, "r": reason, "a": author, "at": now.isoformat(), "dv": derivation or ""},
    )
    return {"created": did, "on": target, "verdict": verdict}


def agenda(conn, domain=None, limit=20):
    """Review queue: decisions that interpret the amended statute first, then highest strength; items with a final verdict
    removed, needs-info kept with its note."""
    disp, byauthor = {}, {}
    for d in _dispositions(conn):
        disp[d["target"]] = d
        if d["verdict"] in ("confirmed", "dismissed") and not str(d["author"]).startswith("model:"):
            byauthor.setdefault(d["target"], {})[d["author"]] = d["verdict"]
    human = {t for t in byauthor}
    disputed = {t for t, a in byauthor.items() if len(set(a.values())) > 1}
    items = []
    for d in derive(conn, domain):
        last = disp.get(d["subject"])
        if d["subject"] in human and d["subject"] not in disputed:
            continue
        d = dict(d)
        d["reading"] = reading(True, d.get("reads"), _window([d]))  # 're-check' for a cites-only decision
        d["disputed"] = d["subject"] in disputed
        d["last_disposition"] = last
        d["model_proposal"] = last if last and str(last["author"]).startswith("model:") else None
        items.append(d)
    items.sort(
        key=lambda d: (
            reads_rank(d),
            -d["strength"],
            d["lag_days"] if d["lag_days"] is not None else 10**9,
            d["subject"],
        )
    )
    return {"open": len(items), "settled": len(human), "items": items[:limit]}


def explain(conn, id_):
    """Proof for one node: every derivation concerning it, premises, verdicts, notes, and ontology classes it maps to."""
    q.require(conn, id_)
    ds = [d for d in derive(conn) if d["subject"] == id_]
    node = q.run(
        conn,
        "MATCH (n {id: $i}) RETURN labels(n)[0] AS label, coalesce(n.text, n.id) AS text, n.domain AS domain",
        {"i": id_},
    )["rows"][0]
    from .export import alignment_terms

    mapped = next((t for t in alignment_terms() if t["term"] == node["label"]), None)
    ds.sort(key=lambda d: (reads_rank(d), -d["strength"], d.get("support") or ""))
    reads = sorted({d["reads"] for d in ds if d.get("reads")}, key=lambda r: r != "interprets")
    st = _statute_view(conn, id_) if node["label"] == "Statute" else None
    return {
        "node": {"id": id_, **node},
        # the rule outcome: 'lost-footing' whenever a rule fires on this node, else 'no-derivation'
        "verdict": "lost-footing" if ds else "no-derivation",
        # what to tell a person: 'lost-footing' or 're-check' (a decision that only cites the amended statute); None
        # when no rule fires. The same key and values as `sovctx check`, the receipt and the page.
        "reading": reading(bool(ds), reads[0] if reads else None, _window(ds)),
        # in words: a statute says what happened to it; an item no rule fires on 'still stands', as in check and the page
        "verdict_text": (st["verdict"] if st else "still stands")
        if not ds
        else verdict_text(True, reads[0] if reads else None, _window(ds)),
        "strength": max((d["strength"] for d in ds), default=0.0),
        "reads": reads[0] if reads else None,
        # a statute is not flagged itself: its own amendments, a repeal, and the flagged decisions that rest on it
        **({"statute": st} if st else {}),
        # a repeal of a statute it rests on, after the decision, is the first thing a reader needs: lifted from the premises
        "repealed": [
            {"statute": d.get("support"), "on": p.get("on"), "lag_days": p.get("lag_days"), "repeal": p["repeal"]}
            for d in ds
            for p in d.get("premises") or []
            if p.get("repeal")
        ],
        "derivations": ds,
        "dispositions": _dispositions(conn, id_),
        "notes": q.recall(conn, id_)["rows"],
        "ontology": mapped["matches"] if mapped else [],
    }


def _statute_view(conn, id_, shown=20):
    """A statute's own history and the flagged decisions that rest on it, interpreting ones first."""
    from . import lookup

    row = lookup._statute_row(conn, id_)  # same status, latest change and repeal date as `sovctx check`
    ev = q.run(
        conn,
        "MATCH (e:Event)-[:AMENDS]->(s:Statute {id: $i}) RETURN toString(e.start_d) AS on ORDER BY on",
        {"i": id_},
        500,
    )["rows"]
    rests = q.run(
        conn,
        "MATCH (o)-[:RESTS_ON]->(s:Statute {id: $i}) "
        "RETURN count(DISTINCT CASE WHEN o:Opinion THEN o END) AS d, count(DISTINCT o) AS n",
        {"i": id_},
        1,
    )["rows"]
    best = {}
    for d in derive(conn):
        if d.get("support") != id_ or not d["rule"].startswith(("R1", "R3")):
            continue
        cur = best.get(d["subject"])
        if cur is None or (reads_rank(d), -d["strength"]) < (reads_rank(cur), -cur["strength"]):
            best[d["subject"]] = d
    deps = []
    for d in sorted(
        best.values(),
        key=lambda d: (
            reads_rank(d),
            -d["strength"],
            d["lag_days"] if d["lag_days"] is not None else 10**9,
            d["subject"],
        ),
    ):
        evs = [p for p in d.get("premises") or [] if "event" in p]
        first = next((p for p in evs if p.get("lag_days") == d["lag_days"]), None)
        rep = [p.get("on") or "" for p in evs if p.get("repeal") == "section"]
        deps.append(
            {
                "id": d["subject"],
                "text": d["text"],
                "reads": d.get("reads"),
                "reading": reading(True, d.get("reads"), _window([d])),
                "verdict_text": verdict_text(True, d.get("reads"), _window([d])),
                "changed_on": (first or {}).get("on") or "",
                "lag_days": d["lag_days"],
                "repealed_on": max(rep) if rep else "",
                "rule": d["rule"],
                "strength": d["strength"],
            }
        )
    return {
        "verdict": row["verdict"],  # repealed, amended or no change on file
        "amendments": len(ev),
        "first_change": str(ev[0]["on"])[:10] if ev else "",
        "latest_change": row["changed_on"],
        "repealed_on": row["repealed_on"],
        "rests_on_it": rests[0]["n"] if rests else 0,  # every item with a RESTS_ON edge to it
        "decisions": rests[0]["d"] if rests else 0,  # of those, court decisions
        "flagged": len(deps),
        "interprets": sum(1 for x in deps if x["reads"] == "interprets"),
        "dependents": deps[:shown],
    }


def audit(conn):
    """Consistency checks between facts. Each finding is a repair proposal; nothing is changed here."""
    f = []
    a = q.run(
        conn,
        "MATCH (o:Opinion)-[r:RESTS_ON {stale: true}]->(s:Statute) WHERE NOT EXISTS { MATCH (:Event)-[:OUTDATES]->(o) } RETURN count(*) AS n",
        limit=1,
    )["rows"][0]["n"]
    f.append(
        {
            "check": "C1 stale-without-event",
            "count": a,
            "meaning": "Decision flagged stale but no amendment event reaches it: flag rests on the source's amended_after field alone.",
            "action": "keep flag, mark basis recorded-flag",
        }
    )
    b = q.run(
        conn, "MATCH (e:Event)-[:OUTDATES]->(o:Opinion) WHERE e.start_d <= o.decided_d RETURN count(*) AS n", limit=1
    )["rows"][0]["n"]
    f.append(
        {
            "check": "C2 event-before-decision",
            "count": b,
            "meaning": "An event marked as outdating a decision took effect before it: contradiction.",
            "action": "remove OUTDATES edge",
        }
    )
    c = q.run(
        conn,
        "MATCH (o:Opinion)-[:RESTS_ON]->(s:Statute)<-[:AMENDS]-(e:Event) WHERE e.start_d > o.decided_d AND NOT EXISTS { MATCH (e)-[:OUTDATES]->(o) } RETURN count(DISTINCT o) AS n",
        limit=1,
    )["rows"][0]["n"]
    f.append(
        {
            "check": "C3 missed-outdating",
            "count": c,
            "meaning": "A later amendment exists on a provision the decision rests on, but no OUTDATES edge links them.",
            "action": "add OUTDATES edge",
        }
    )
    d = q.run(
        conn,
        "MATCH (r:Rule)-[x:RESTS_ON {review: true}]->(s:Statute) WHERE NOT EXISTS { MATCH (:Event)-[:AMENDS]->(s) } RETURN count(*) AS n",
        limit=1,
    )["rows"][0]["n"]
    f.append(
        {
            "check": "C4 review-without-event",
            "count": d,
            "meaning": "Rule flagged for review with no amendment events on its statute.",
            "action": "clear flag",
        }
    )
    e = q.run(conn, "MATCH (e:Event) WHERE e.start_d IS NULL OR e.end_d IS NULL RETURN count(*) AS n", limit=1)["rows"][
        0
    ]["n"]
    f.append(
        {
            "check": "C5 event-untyped-dates",
            "count": e,
            "meaning": "Event lacks typed start or end date; it cannot take part in as-of queries.",
            "action": "re-run typed statements",
        }
    )
    return {"findings": f, "ok": all(x["count"] == 0 for x in f if x["check"] != "C1 stale-without-event")}


def summarize(conn, domain=None):
    """Counts by rule, domain and evidence basis: how much of the 'lost footing' signal is strongly evidenced."""
    import collections

    ds = derive(conn, domain)
    by = collections.Counter((d["rule"], d["domain"], d["basis"]) for d in ds)
    return {
        "derived": len(ds),
        "by_rule_domain_basis": [{"rule": r, "domain": dm, "basis": b, "n": n} for (r, dm, b), n in sorted(by.items())],
        "strong": sum(1 for d in ds if d["strength"] >= 0.9),
        "params": params(),
    }


def ontology(term=None):
    """Cross-ontology view of ontology/alignment.ttl: per sovctx class its external matches, and the inverse index
    (external class -> sovctx classes that map to it) used to see which domains meet at one shared concept."""
    from .export import alignment_terms

    terms = alignment_terms()
    inv = {}
    for t in terms:
        for m in t["matches"]:
            inv.setdefault(m["target"], []).append({"term": t["term"], "rel": m["rel"]})
    shared = {k: v for k, v in inv.items() if len({x["term"] for x in v}) > 1}
    if term:
        return {
            "term": term,
            "mappings": [t for t in terms if t["term"] == term],
            "also_maps_to_same_targets": {k: v for k, v in shared.items() if any(x["term"] == term for x in v)},
        }
    return {"terms": len(terms), "targets": len(inv), "shared_targets": shared}


def triage(conn, domain=None, limit=20, prm=None):
    """Group flags by root cause (the support that changed) and rank by strength x reach. One fix clears many flags,
    often across domains; each group carries a concrete next action."""
    import math

    ds = derive(conn, domain, prm)
    groups = {}
    for d in ds:
        if d.get("support"):
            groups.setdefault(d["support"], []).append(d)
    if not groups:
        return {"groups": [], "flags": len(ds)}
    ids = list(groups)
    meta = {
        r["id"]: r
        for r in q.run(
            conn,
            "MATCH (s) WHERE s.id IN $i OPTIONAL MATCH (e:Event)-[:AMENDS]->(s) RETURN s.id AS id, labels(s)[0] AS label, coalesce(s.text, s.id) AS text, count(e) AS events, max(e.start_d) AS last",
            {"i": ids},
            10**6,
        )["rows"]
    }
    sound = {}
    studies = [i for i in ids if meta.get(i, {}).get("label") == "Study"]
    if studies:
        for r in q.run(
            conn,
            "MATCH (r)-[x:RESTS_ON]->(s:Study) WHERE r.id IN $r RETURN r.id AS id, sum(CASE WHEN x.stale IS NULL THEN 1 ELSE 0 END) AS sound",
            {"r": list({d["subject"] for i in studies for d in groups[i]})},
            10**6,
        )["rows"]:
            sound[r["id"]] = r["sound"]
    out = []
    for sup, g in groups.items():
        m = meta.get(sup, {"label": "?", "text": sup, "events": 0, "last": None})
        direct = [d for d in g if d["hops"] == 0]
        doms = sorted({d["domain"] for d in g})
        mean = sum(d["strength"] for d in g) / len(g)
        if m["label"] == "Statute":
            nd = sum(1 for d in direct if d["label"] == "Opinion")
            nr = sum(1 for d in g if d["label"] in ("Rule", "Computation"))
            act = (
                f"Read the current text of {m['text'].split(chr(10))[0][:70]} (last amended {str(m['last'])[:10] if m['last'] else 'date unknown'}). Re-verify {nd} decision(s) before citing them"
                + (f"; re-check {nr} tax rule/computation(s) and refresh their as-of date" if nr else "")
                + "."
            )
        elif m["label"] == "Study":
            none = sum(1 for d in direct if sound.get(d["subject"], 0) == 0)
            act = (
                f"Retracted evidence under {len(direct)} recommendation(s): {none} have no sound study left (withdraw or re-review); "
                f"{len(direct) - none} keep other support (downgrade evidence level and cite the remaining studies)."
            )
        else:
            act = f"Re-check {m['label']} {sup}: {len(g)} dependent(s) rest on it."
        out.append(
            {
                "root_cause": sup,
                "kind": m["label"],
                "what": str(m["text"])[:100],
                "domains": doms,
                "flags": len(g),
                "direct": len(direct),
                "mean_strength": round(mean, 3),
                "priority": round(mean * math.log2(1 + len(g)), 3),
                "events": m["events"],
                "last_change": str(m["last"])[:10] if m["last"] else None,
                "action": act,
            }
        )
    out.sort(key=lambda x: (-x["priority"], x["root_cause"]))
    return {
        "flags": len(ds),
        "root_causes": len(out),
        "cross_domain": sum(1 for x in out if len(x["domains"]) > 1),
        "groups": out[:limit],
    }


def brief(conn, domain=None, limit=10):
    """Markdown hand-off for a reviewer or agent: top root causes with actions, then the strongest individual flags."""
    t = triage(conn, domain, limit)
    L = [
        f"# Reliance brief{' (' + domain + ')' if domain else ''}",
        "",
        f"{t['flags']} flags from {t['root_causes']} root causes; {t['cross_domain']} touch more than one domain.",
        "",
        "Strength: 1.0 amendment parsed from public statute history; 0.6 decision metadata only; 0.5 review window; x0.7 per inherited hop. A flag means: check, not: wrong.",
        "",
    ]
    for i, g in enumerate(t["groups"], 1):
        L += [
            f"{i}. **{g['what']}** ({g['kind']}, {', '.join(g['domains'])}): {g['flags']} flags, strength {g['mean_strength']}, last change {g['last_change'] or 'unknown'}.",
            f"   Action: {g['action']}",
        ]
    top = agenda(conn, domain, 5)["items"]
    L += ["", "Strongest open flags:"] + [
        f"- {d['text'][:90]} ({d['strength']}, {d['basis']}); proof: `sovctx why {d['subject']}`" for d in top
    ]
    return {"markdown": "\n".join(L), "root_causes": t["root_causes"]}


FIXES = {
    "C2 event-before-decision": (
        "MATCH (e:Event)-[x:OUTDATES]->(o:Opinion) WHERE e.start_d <= o.decided_d",
        "DELETE x",
        "removed OUTDATES edges for events that took effect before the decision",
    ),
    "C4 review-without-event": (
        "MATCH (r:Rule)-[x:RESTS_ON {review: true}]->(s:Statute) WHERE NOT EXISTS { MATCH (:Event)-[:AMENDS]->(s) }",
        "SET x.review = false",
        "cleared review flags on statutes with no amendment events",
    ),
}


def audit_fix(conn, apply=False):
    """Repair the two audit findings that are always safe: a contradiction (C2) and a flag with no event behind it (C4).
    Dry run by default: reports what would change. With apply=True the change is written and counted again.
    C1, C3 and C5 need a person or a re-run of the typed statements, so they are only reported."""
    before = {f["check"]: f["count"] for f in audit(conn)["findings"]}
    out = []
    for check, (match, change, did) in FIXES.items():
        n = before.get(check, 0)
        if apply and n:
            conn.execute(f"{match} {change}")
        out.append({"check": check, "count": n, "action": did if apply else "would have " + did[0].lower() + did[1:]})
    after = {f["check"]: f["count"] for f in audit(conn)["findings"]} if apply else before
    return {
        "applied": apply,
        "fixes": out,
        "left": {k: v for k, v in after.items() if v and k not in FIXES},
        "hint": None if apply else "Dry run. Add --apply to write; the rest need a person (see audit).",
    }
