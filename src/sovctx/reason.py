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
        "WITH a, b, r, collect({src: e.source, lag: x.lag_days, ev: e.id}) AS evs "
        "RETURN a.id AS id, a.domain AS domain, labels(a)[0] AS label, coalesce(a.text, a.id) AS text, b.id AS support, r.stale_reason AS why, evs",
        pr,
        limit,
    )["rows"]
    for r in rows:
        evs = [e for e in r["evs"] if e.get("ev") and e.get("lag") is not None]
        best = max(evs, key=lambda e: 1 if e["src"] == "corpus-history" else 0) if evs else {}
        basis = best.get("src") or "recorded-flag"
        lag = min((e["lag"] for e in evs if e.get("lag") is not None), default=None)
        s = _strength(basis, lag, p)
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
            "premises": [{"edge": f"{r['id']} -RESTS_ON-> {r['support']}", "stale": True, "reason": r["why"]}]
            + [{"event": e["ev"], "source": e["src"], "lag_days": e["lag"]} for e in evs[:3]],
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
    """Review queue: highest strength first, items with a final verdict removed, needs-info kept with its note."""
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
        d["disputed"] = d["subject"] in disputed
        d["last_disposition"] = last
        d["model_proposal"] = last if last and str(last["author"]).startswith("model:") else None
        items.append(d)
    items.sort(key=lambda d: (-d["strength"], d["lag_days"] if d["lag_days"] is not None else 10**9, d["subject"]))
    return {"open": len(items), "settled": len(human), "items": items[:limit]}


def strength_word(x):
    """strong / medium / weak, the same 0.9 line `summary` uses for strong."""
    return "strong" if x >= 0.9 else "medium" if x >= 0.6 else "weak"


def queue(conn, domain=None, per_column=50, leases=None):
    """Review board data: four columns over the same flags `agenda` ranks. Read-only; nothing here records a verdict.

    new      no verdict and nobody holding it
    looking  a model proposal, needs-info, or two people disagree
    claimed  an active lease holds the node (leases: rows from coord.leases, passed in so tests need no store)
    settled  a person confirmed or dismissed it and nobody disagrees (most recent first)
    A card says what changed (basis, lag), how strong it is in words, and who holds or settled it. A flag means a source this rests on
    changed after it, never that the decision is wrong.
    """
    held = {x["target"]: x for x in (leases or [])}
    ag = agenda(conn, domain, 10**6)
    cols = {"new": [], "looking": [], "claimed": [], "settled": []}
    for d in ag["items"]:
        last, lease = d["last_disposition"], held.get(d["subject"])
        card = {
            "id": d["subject"],
            "text": d["text"],
            "label": d["label"],
            "domain": d["domain"],
            "rule": d["rule"],
            "strength": d["strength"],
            "word": strength_word(d["strength"]),
            "basis": d["basis"],
            "lag_days": d["lag_days"],
            "support": d.get("support", ""),
            "note": (last or {}).get("reason", "") if last else "",
            "who": (lease or {}).get("agent", "") or ((last or {}).get("author", "") if last else ""),
        }
        if lease:
            cols["claimed"].append({**card, "who": lease["agent"], "note": lease.get("intent") or card["note"]})
        elif d["disputed"] or d["model_proposal"] or (last and last["verdict"] == "needs-info"):
            card["state"] = "disputed" if d["disputed"] else "proposal" if d["model_proposal"] else "needs-info"
            cols["looking"].append(card)
        else:
            cols["new"].append(card)
    human = {}
    for x in _dispositions(conn):
        if x["verdict"] in ("confirmed", "dismissed") and not str(x["author"]).startswith("model:"):
            human[x["target"]] = x
    open_ids = {d["subject"] for d in ag["items"]}
    settled = [x for t, x in human.items() if t not in open_ids]
    settled.sort(key=lambda x: str(x["at"]), reverse=True)
    for x in settled:
        cols["settled"].append(
            {
                "id": x["target"],
                "text": x["target"],
                "label": "",
                "domain": "",
                "rule": "",
                "strength": 0.0,
                "word": "",
                "basis": "",
                "lag_days": None,
                "support": "",
                "note": x["reason"],
                "who": x["author"],
                "state": x["verdict"],
                "at": x["at"],
            }
        )
    out = {"asof_domain": domain or "", "columns": []}
    for key in ("new", "looking", "claimed", "settled"):
        rows = cols[key]
        out["columns"].append(
            {"id": key, "count": len(rows), "cards": rows[:per_column], "more": max(0, len(rows) - per_column)}
        )
    return out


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
    ds.sort(key=lambda d: -d["strength"])
    return {
        "node": {"id": id_, **node},
        "verdict": "lost-footing" if ds else "no-derivation",
        "strength": ds[0]["strength"] if ds else 0.0,
        "derivations": ds,
        "dispositions": _dispositions(conn, id_),
        "notes": q.recall(conn, id_)["rows"],
        "ontology": mapped["matches"] if mapped else [],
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
