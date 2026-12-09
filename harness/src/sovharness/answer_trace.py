"""One trace per answer: every step from the question to the verdict, with its gate, its numbers and its reason, in plain words.

Steps (each is a TraceStep; a gate passes or fails and says why):
  1 question   what was asked, what was recognised in it (law, decision, date, state)
  2 route      which kind of question it is: a probability for every candidate, the one chosen, and the rule that chose it
  3 plan       the program that answers it; the code check (allowed calls only) and the Cypher check on every query it ran
  4 evidence   the rows that came back and the graph nodes they name
  5 covers     the answer has every field this kind of question needs, names real nodes, and is about what was asked
  6 badge      the Trust badge rubric, one line per criterion: value, weight, points, and the pass mark
  7 receipt    what the answer rests on, frozen with a hash, then re-checked against today's graph
  8 alignment  every step matches the ontology and the link rules (labels, relationship types, link evidence)
  9 verdict    Answer, Check this, Ask back or Out of scope, with the first gate that failed and what to do next

Probabilities: the router is a decision list (it picks; it does not score). The trace adds a score per candidate so a person can
see how close the call was: each rule's conditions are features, an intent's strength is its best rule's share of met conditions,
and a softmax with a temperature fitted on the labelled questions turns strengths into probabilities. They are not proof; the
fit and its error on held-out questions are reported with every trace (`calibration`).

Reads only. `save=True` writes the trace into the agent's working copy (never the committed store) on the ToolCall/Session
records of sovctx.trace: (:Session)-[:HAS_CALL]->(:ToolCall {name:'sovctx_trace', status:'read'})-[:HAS_STEP]->(:TraceStep),
and (:ToolCall)-[:TOUCHED]->(evidence nodes), so `trace.lineage` sees what an answer read.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import re
import time
from functools import lru_cache
from pathlib import Path

from sovctx import cypher_guard, reliance
from sovctx import queries as q

from . import codemode, grounding
from . import intent as I
from . import intent_graph as IG

SCHEMA = "sovctx-answer-trace/0.1"
ROOT = Path(__file__).resolve().parents[3]
BENCH = ROOT / "harness" / "bench"
# what each slot must point at in the graph (ontology class of the slot value)
SLOT_LABEL = {"statute": "Statute", "opinion": "Opinion", "subject": ("Statute", "Opinion")}
GATES = ("clear", "safe", "found", "covers", "badge", "receipt", "aligned")
PLAIN = {
    "clear": "We know what kind of question this is",
    "safe": "The program and its queries only read, and use names the graph has",
    "found": "The graph returned evidence",
    "covers": "The answer has what this kind of question needs",
    "badge": "Trust badge: every stated fact checks out against the graph",
    "receipt": "What it rests on still matches today's graph",
    "aligned": "Every step matches the ontology and link rules",
}
NEXT = {
    "clear": "Name a law, a decision or a state, and say what you want to know.",
    "safe": "Rephrase; the plan used a call or a name that is not allowed.",
    "found": "Try a nearby law or decision; nothing in the graph matched.",
    "covers": "The answer is missing a part. Re-run, or read the source.",
    "badge": "A stated fact did not check out. Use the values the query returned.",
    "receipt": "The support changed since the answer was frozen. Re-read the source.",
    "aligned": "A step used a label or link the ontology does not allow.",
}


# ------------------------------------------------------------------------------------------------------------ recording
class Recorder:
    """Wraps a connection; logs every Cypher statement the plan runs so each one can be checked and shown."""

    def __init__(self, conn):
        self._c, self.log = conn, []

    def execute(self, stmt, params=None):
        t0 = time.perf_counter()
        cur = self._c.execute(stmt, params or {})
        self.log.append({"cypher": stmt, "params": params or {}, "ms": round((time.perf_counter() - t0) * 1000, 3)})
        return cur

    def __getattr__(self, k):
        return getattr(self._c, k)


# -------------------------------------------------------------------------------------------------------- probabilities
def _conditions(r):
    """A rule's conditions as (name, test) pairs over (cue hits, slots present, lowered text)."""
    out = []
    if r.get("nc"):
        out.append((f"cue {r['nc']}", lambda h, p, t, n=r["nc"]: bool(h.get(n))))
    for x in r.get("ns") or []:
        out.append((f"has {x}", lambda h, p, t, x=x: bool(p.get(x))))
    for x in r.get("fs") or []:
        out.append((f"no {x}", lambda h, p, t, x=x: not p.get(x)))
    for x in r.get("fc") or []:
        out.append((f"no cue {x}", lambda h, p, t, x=x: not h.get(x)))
    if r.get("_rx") is not None:
        out.append((f"matches /{r['rx']}/", lambda h, p, t, rx=r["_rx"]: bool(rx.search(t))))
    return out


def strengths(router: IG.Router, low: str, s: dict) -> dict:
    """Per intent: best rule's share of met conditions, and which conditions met or missed."""
    hit = {n: rx.search(low) is not None for n, rx in router.c.cues.items()}
    present = {k: bool(s.get(k)) for k in ("statute", "opinion", "date", "state")}
    best: dict = {}
    for r in router.c.rules:
        conds = _conditions(r)
        if not conds:
            continue
        met = [n for n, f in conds if f(hit, present, low)]
        share = len(met) / len(conds)
        cur = best.get(r["intent"])
        if cur is None or share > cur["share"]:
            best[r["intent"]] = {
                "share": share,
                "met": met,
                "missed": [n for n, _ in conds if n not in met],
                "rule": r["p"],
            }
    return best


def probabilities(st: dict, temp: float, unclear: float, chosen: str | None = None, bonus: float = 0.0) -> dict:
    """Softmax over condition shares; the rule that fired adds `bonus` to its intent (the decision list is evidence too)."""
    logits = {k: v["share"] / temp for k, v in st.items()}
    logits["unclear"] = unclear / temp
    if chosen in logits:
        logits[chosen] += bonus
    m = max(logits.values())
    z = sum(math.exp(v - m) for v in logits.values())
    return {k: math.exp(v - m) / z for k, v in sorted(logits.items(), key=lambda kv: -kv[1])}


def _labelled(name):
    f = BENCH / name
    return json.loads(f.read_text()) if f.exists() else []


def _route_feats(router, text):
    norm = I.normalize(text)
    s, _ = I.extract(router.conn, norm)
    return strengths(router, norm.lower(), s), router.route(text)["intent"]


def fit(router: IG.Router) -> dict:
    """Fit temperature and the 'unclear' level on the tuned questions; report accuracy and calibration on held-out questions."""
    train = _labelled("intent_questions.json") + _labelled("intent_questions_blind2.json")
    test = _labelled("intent_questions_heldout.json")
    tr = [(*_route_feats(router, x["q"]), x["intent"]) for x in train]
    grid = [
        (t, u, b) for t in (0.05, 0.1, 0.2, 0.3, 0.5) for u in (0.5, 0.7, 0.9) for b in (0.0, 1.0, 2.0, 3.0, 4.0, 5.0)
    ]

    def nll(t, u, b, data):
        n = max(len(data), 1)
        return -sum(math.log(max(probabilities(st, t, u, ch, b).get(y, 0.0), 1e-9)) for st, ch, y in data) / n

    t, u, bonus = min(grid, key=lambda g: nll(*g, tr))
    ev, bins = [], {}
    for x in test:
        st, chosen = _route_feats(router, x["q"])
        p = probabilities(st, t, u, chosen, bonus)
        pc = p.get(chosen, 0.0)
        ok = chosen == x["intent"]
        ev.append((pc, ok))
        b = min(int(pc * 5), 4)
        bins.setdefault(b, []).append((pc, ok))
    n = len(ev) or 1
    ece = sum(abs(sum(p for p, _ in v) / len(v) - sum(o for _, o in v) / len(v)) * len(v) / n for v in bins.values())
    return {
        "temperature": t,
        "unclear_level": u,
        "rule_bonus": bonus,
        "fit_on": f"{len(tr)} labelled questions (tuned set, not held out)",
        "checked_on": f"{len(ev)} more questions; the rules were tuned on these too, so this is not a clean test",
        "router_accuracy": round(sum(o for _, o in ev) / n, 3),
        "mean_score_of_choice": round(sum(p for p, _ in ev) / n, 3),
        "calibration_error": round(ece, 3),
        "say": "Scores show how close the call was. They come from a fit on our own questions, so treat them as a guide, not proof.",
    }


_CAL: dict = {}


def calibration(router):
    key = router.c.source + str(id(router.c))
    if key not in _CAL:
        _CAL.clear()
        _CAL[key] = fit(router)
    return _CAL[key]


# ------------------------------------------------------------------------------------------------------------- alignment
@lru_cache(maxsize=1)
def _ontology():
    import yaml

    o = yaml.safe_load((ROOT / "ontology" / "sovctx.ogs.yaml").read_text())
    links = yaml.safe_load((ROOT / "spec" / "links" / "links.yaml").read_text())
    rel_of_kind = {v["rel"]: {"kind": k, **v} for k, v in links["kinds"].items()}
    undeclared = set(
        re.findall(r"\b[A-Z][A-Z_]+\b", o.get("description", ""))
    )  # rel types the spec names as multi-pair
    return {
        "labels": {v.get("label", k) for k, v in (o.get("nodes") or {}).items()},
        "rels": set(o.get("relationships") or {}) | undeclared,
        "links": rel_of_kind,
        "link_provenance": links.get("provenance", []),
    }


def _labels_of(conn, ids):
    if not ids:
        return {}
    rows = q.run(conn, "MATCH (n) WHERE n.id IN $i RETURN n.id AS id, labels(n) AS l", {"i": sorted(ids)}, len(ids) + 1)
    return {r["id"]: r["l"] for r in rows["rows"]}


def _domain_classes(conn, domain):
    """Labels on either side of RESTS_ON in one domain: the dependency pattern every lens shares."""
    rows = q.run(
        conn,
        "MATCH (a)-[:RESTS_ON]->(b) WHERE a.domain = $d RETURN DISTINCT labels(a)[0] AS a, labels(b)[0] AS b",
        {"d": domain},
        200,
    )["rows"]
    return {x for r in rows for x in (r["a"], r["b"])}


def align(conn, route, labels_of, queries, evidence_edges, claims, intent_classes) -> list[dict]:
    """Each check: step, what, ok, why. Names come from the store schema plus the ontology spec; links from links.yaml."""
    ont, sch = _ontology(), cypher_guard.schema_of(conn)
    known_labels, known_rels = ont["labels"] | sch.labels, ont["rels"] | sch.rel_types
    out = []
    for slot, want in SLOT_LABEL.items():
        v = route["slots"].get(slot)
        if not v:
            continue
        want = (want,) if isinstance(want, str) else want
        got = labels_of.get(v) or []
        ok = any(x in got for x in want)
        out.append(
            {
                "step": "route",
                "what": f"{slot} {v} is a {' or '.join(want)}",
                "ok": ok,
                "why": f"it is {', '.join(got) or 'not in the graph'}",
            }
        )
    for i, x in enumerate(queries):
        rep = x["guard"]
        for lab in rep["used"]["labels"]:
            out.append(
                {
                    "step": "plan",
                    "what": f"query {i + 1} label {lab}",
                    "ok": lab in known_labels,
                    "why": "in the ontology"
                    if lab in ont["labels"]
                    else "in the store"
                    if lab in sch.labels
                    else "unknown",
                }
            )
        for rel in rep["used"]["relationships"]:
            out.append(
                {
                    "step": "plan",
                    "what": f"query {i + 1} relationship {rel}",
                    "ok": rel in known_rels,
                    "why": "in the ontology"
                    if rel in ont["rels"]
                    else "in the store"
                    if rel in sch.rel_types
                    else "unknown",
                }
            )
    ev_labels = sorted({lab for ls in labels_of.values() for lab in ls})
    if intent_classes:
        dom = route["slots"].get("domain") or "law"
        allowed = set(intent_classes) | {"Jurisdiction", "Disposition"}
        if dom != "law":  # the catalogue names law classes; other lenses use their own RESTS_ON pattern
            allowed |= _domain_classes(conn, dom)
        extra = [x for x in ev_labels if x not in allowed]
        out.append(
            {
                "step": "evidence",
                "what": f"evidence is about {', '.join(sorted(allowed))}",
                "ok": not extra,
                "why": "all evidence nodes are of those kinds" if not extra else f"also read {', '.join(extra)}",
            }
        )
    for e in evidence_edges:
        rule = ont["links"].get(e["type"])
        if not rule:
            continue
        need = [*rule.get("needs", []), *ont["link_provenance"]]
        miss = [k for k in need if e["props"].get(k) in (None, "")]
        out.append(
            {
                "step": "evidence",
                "what": f"link {e['a']} -{e['type']}-> {e['b']} ({rule['kind']})",
                "ok": not miss,
                "why": "has " + ", ".join(need) if not miss else "missing " + ", ".join(miss),
            }
        )
    for c in claims:
        out.append(
            {
                "step": "badge",
                "what": f"claim {c['said']!r} uses a known fact type",
                "ok": bool(c.get("schema_ok")),
                "why": c.get("predicate") or c.get("kind") or "no fact type",
            }
        )
    return out


# ---------------------------------------------------------------------------------------------------------------- trace
def _parts(intent, fx, ans, slots):
    """Plain answer sentences built only from computed facts, each with the node it is about and the rows that back it,
    so the Trust badge has something to check when no draft is given. Model outputs (forecast chance) are labelled, not checked."""
    st = slots.get("statute")
    prov = f"§ {fx['provision']}" if fx.get("provision") else "the law"
    if intent == "good_law":
        sup = [x for x in ans.get("supports", []) if isinstance(x, dict)]
        stale = [x for x in sup if x.get("stale")]
        subj = ans.get("subject") or ""
        out = []
        if subj.startswith("opinion:"):
            row = {"subject": subj, "supports_total": len(sup), "stale_supports": len(stale)}
            noun = "law" if len(sup) == 1 else "laws"
            out.append((f"It rests on {len(sup)} {noun}; {len(stale)} amended after the decision.", subj, {}, [row]))
        if stale:
            y = str(stale[0].get("last_amended") or "")[:4]
            out.append((f"§ {fx.get('stale_provision')} was amended in {y}.", stale[0]["id"], {}, [stale[0]]))
        elif subj.startswith("statute:") and ans.get("last_amended"):
            row = {"statute": subj, "last_amended": ans.get("last_amended")}
            out.append((f"{prov} was last amended in {str(ans['last_amended'])[:4]}.", subj, {}, [row]))
        return out
    if intent == "what_changed":
        row = {"statute": st, "changes": len(ans.get("events") or []), "last_amended": ans.get("last_amended")}
        return [
            (f"{prov} changed {row['changes']} times; last amended in {fx.get('last_amended_year')}.", st, {}, [row])
        ]
    if intent == "blast_radius":
        return [
            (
                f"{fx.get('count')} items rest on {prov}.",
                st,
                {},
                [{"statute": st, "dependents_total": ans.get("dependents_total")}],
            )
        ]
    if intent == "as_of":
        row = {"statute": st, "outdated_by_then": ans.get("outdated_by_then")}
        return [
            (
                f"As of that date, {row['outdated_by_then']} had been passed by an amendment. That counts decisions resting on {prov}.",
                st,
                {"date": slots.get("date")},
                [row],
            )
        ]
    if intent == "forecast":
        y = str(ans.get("last_amended") or "")[:4]
        row = {"statute": st, "last_amended": ans.get("last_amended")}
        return [
            (
                f"{prov} was last amended in {y}. Chance of a change in the period asked: {ans.get('probability')} (a base rate, not a checked fact).",
                st,
                {},
                [row],
            )
        ]
    if intent == "jurisdiction":
        jid = f"jur:US-{ans.get('state')}"
        row = {"jurisdiction": jid, "flagged": ans.get("flagged"), "decisions": ans.get("decisions")}
        return [(f"{ans.get('flagged')} flagged; {ans.get('decisions')} decisions in this state.", jid, {}, [row])]
    if intent == "review_queue" and ans.get("items"):
        it = ans["items"][0]
        rc = it["root_cause"]
        row = {"statute": rc, "root_cause": rc, "last_amended": it.get("last_change")}
        if rc.startswith("statute:") and it.get("last_change"):
            y = str(it["last_change"])[:4]
            return [(f"First in the queue: § {rc.split('§')[-1].strip()}, last amended in {y}.", rc, {}, [row])]
        return [(f"First in the queue: {rc}.", rc, {}, [row])]
    return []


def _step(n, kind, title, gate=None, passed=None, why="", data=None):
    return {"n": n, "kind": kind, "title": title, "gate": gate, "passed": passed, "why": why, "data": data or {}}


def build(conn, question: str, draft: str | None = None, receipt: dict | None = None, today: str | None = None) -> dict:
    t0 = time.perf_counter()
    router = IG.Router(conn)
    cal = calibration(router)
    norm = I.normalize(question)
    s, cand = I.extract(conn, norm)
    route = router.route(question)
    st = strengths(router, norm.lower(), s)
    probs = probabilities(st, cal["temperature"], cal["unclear_level"], route["intent"], cal["rule_bonus"])
    words = probabilities(st, cal["temperature"], cal["unclear_level"])  # the words alone, without the rule that fired
    wtop = list(words.items())
    word_margin = wtop[0][1] - (wtop[1][1] if len(wtop) > 1 else 0.0)
    steps, gates = [], {}

    def gate(name, ok, why):
        gates[name] = {"passed": bool(ok), "say": PLAIN[name], "why": why}
        return bool(ok)

    steps.append(
        _step(
            1,
            "question",
            "What was asked",
            why="recognised: "
            + (
                ", ".join(f"{k} {v}" for k, v in s.items() if k in ("statute", "opinion", "date", "state"))
                or "nothing specific"
            ),
            data={
                "text": question,
                "recognised": {k: v for k, v in s.items() if k in ("statute", "opinion", "date", "state", "months")},
                "unresolved": s.get("unresolved_citation"),
                "candidates": cand[:5],
            },
        )
    )
    chosen = route["intent"]
    top = list(probs.items())
    margin = top[0][1] - (top[1][1] if len(top) > 1 else 0.0)
    ok = chosen not in ("unclear",) and not route["missing"]
    gate(
        "clear",
        ok,
        f"chose {chosen} by rule {route['rule']}"
        + (f"; leaning {route['leaning']} but missing {', '.join(route['missing'])}" if route["leaning"] else "")
        + ("; close call on the words alone, read the candidates" if word_margin < 0.1 else "")
        + f"; score {probs.get(chosen, 0):.2f}, next best {top[1][0] if top[0][0] == chosen else top[0][0]} "
        f"{(top[1][1] if top[0][0] == chosen else top[0][1]):.2f}",
    )
    steps.append(
        _step(
            2,
            "route",
            "Which kind of question",
            "clear",
            gates["clear"]["passed"],
            gates["clear"]["why"],
            {
                "chosen": chosen,
                "leaning": route["leaning"],
                "rule": route["rule"],
                "missing": route["missing"],
                "ask_back": route["ask"],
                "candidates": [
                    {
                        "intent": k,
                        "p": round(v, 3),
                        "words_only": round(words.get(k, 0.0), 3),
                        "met": st.get(k, {}).get("met", []),
                        "missed": st.get(k, {}).get("missed", []),
                    }
                    for k, v in top[:5]
                ],
                "margin": round(margin, 3),
                "words_only_margin": round(word_margin, 3),
                "agrees_with_scores": top[0][0] == chosen,
                "ms": route["ms"],
            },
        )
    )
    if chosen == "out_of_scope" or not gates["clear"]["passed"]:
        verdict = "out_of_scope" if chosen == "out_of_scope" else "ask_back"
        if chosen == "out_of_scope":
            gates["clear"] = {
                "passed": True,
                "say": PLAIN["clear"],
                "why": "asks what to do; that is advice, out of scope",
            }
        return _finish(question, steps, gates, verdict, route, probs, cal, t0, touched=[])

    p = I.Parsed(
        chosen,
        {
            **{k: None for k in ("statute", "date", "subject", "state")},
            "months": 12,
            "domain": "law",
            "limit": 5,
            **route["slots"],
        },
    )
    prog = I.plan(p)
    rec = Recorder(conn)
    code_problems = codemode.check(prog)
    ans, err = None, None
    if not code_problems:
        try:
            ans = I.execute(rec, prog)
        except q.QueryError as e:
            err = f"{e} ({e.hint})"
    queries = [
        {
            "cypher": x["cypher"],
            "params": x["params"],
            "ms": x["ms"],
            "guard": cypher_guard.check(conn, x["cypher"], x["params"]).as_dict(),
        }
        for x in rec.log
    ]
    bad_q = [i + 1 for i, x in enumerate(queries) if not x["guard"]["ok"]]
    gate(
        "safe",
        not code_problems and not bad_q,
        "program uses allowed calls only; "
        + (
            f"{len(queries)} queries, all read-only with known names"
            if not bad_q
            else f"queries {bad_q} failed the check"
        )
        if not code_problems
        else "; ".join(code_problems),
    )
    steps.append(
        _step(
            3,
            "plan",
            "How it was answered",
            "safe",
            gates["safe"]["passed"],
            gates["safe"]["why"],
            {"program": prog, "code_check": code_problems or ["ok"], "queries": queries},
        )
    )

    ids = sorted(I._ids(ans, set())) if isinstance(ans, dict) else []
    labels_of = _labels_of(conn, set(ids) | {v for v in route["slots"].values() if isinstance(v, str) and ":" in v})
    edges = []
    if ids:
        edges = [
            {"a": r["a"], "type": r["t"], "b": r["b"], "props": r["p"]}
            for r in q.run(
                conn,
                "MATCH (a)-[r]->(b) WHERE a.id IN $i AND b.id IN $i RETURN a.id AS a, type(r) AS t, b.id AS b, properties(r) AS p",
                {"i": ids},
                500,
            )["rows"]
        ]
    found = isinstance(ans, dict) and not err and (bool(ids) or any(v not in (None, [], 0) for v in ans.values()))
    gate(
        "found", found, err or (f"{len(ids)} graph nodes named, {len(edges)} links among them" if found else "no rows")
    )
    steps.append(
        _step(
            4,
            "evidence",
            "What the graph returned",
            "found",
            found,
            gates["found"]["why"],
            {
                "answer": ans,
                "nodes": [{"id": i, "labels": labels_of.get(i, [])} for i in ids[:50]],
                "links": edges[:50],
            },
        )
    )

    problems = I.verify(conn, p, ans) if found else ["no answer"]
    gate(
        "covers", not problems, "all required parts present and on target" if not problems else "; ".join(problems[:4])
    )
    steps.append(
        _step(
            5,
            "covers",
            "Does the answer fit the question",
            "covers",
            not problems,
            gates["covers"]["why"],
            {"required": list(I.CATALOGUE[chosen].fields), "problems": problems},
        )
    )

    fx = I.facts(p, ans) if found else {}
    subject = route["slots"].get("subject") or route["slots"].get("statute")
    parts = _parts(chosen, fx, ans, route["slots"]) if found and isinstance(ans, dict) else []
    if draft:  # the person's own words, sentence by sentence, each checked about the node it names
        rows_all = [r for _, _, _, rows in parts for r in rows]
        ev_ids = sorted(I._ids(ans, set())) if found else []
        parts = []
        for sent in [x for x in re.split(r"(?<=[.!?])\s+", draft.strip()) if x]:
            named = [i for i in ev_ids if i.startswith("statute:") and i.split("§")[-1].strip() in sent]
            parts.append((sent, named[0] if named else subject, {"date": route["slots"].get("date")}, rows_all))
    text = " ".join(x[0] for x in parts)
    led = grounding.Ledger()
    for _, _, _, rows in parts:
        led.add(
            "sovctx_ask", rows, prog, route["slots"]
        )  # rows come from the answer above; the badge re-runs each fact in the graph
    gs = [grounding.ground(conn, t_, about, led, params=prm) for t_, about, prm, _ in parts if about]
    g = None
    if gs:
        claims = [c for x in gs for c in x["claims"]]
        g = grounding._summarize(
            conn, text, parts[0][1], claims, led, gs[0]["facts_version"]
        )  # one rule over all claims
    claim_subject = [x[1] for x in parts]
    rubric = []
    if g:
        for k, w in g["weights"].items():
            v = g["parts"][k]
            rubric.append({"criterion": k, "value": v, "weight": w, "points": round(v * w, 3)})
        missing_facts = I.verify_text(fx, text) if draft else []
        badge_ok = g["verdict"] == "accept" and not missing_facts
        why = grounding.badge(g) + ("" if not missing_facts else f"; the draft leaves out {', '.join(missing_facts)}")
    else:
        badge_ok, why, missing_facts = False, "nothing to check: the answer states no fact about one node", []
    gate("badge", badge_ok, why)
    steps.append(
        _step(
            6,
            "badge",
            "Trust badge, criterion by criterion",
            "badge",
            badge_ok,
            why,
            {
                "text": text,
                "from_draft": bool(draft),
                "rubric": rubric,
                "checked_about": claim_subject,
                "score": g and g["score"],
                "pass_mark": grounding.ACCEPT,
                "rule": "Accept only if no claim is contradicted, unsupported or untyped, at least one is grounded, and the exact score is at least the pass mark.",
                "claims": [
                    {
                        k: c.get(k)
                        for k in (
                            "said",
                            "kind",
                            "status",
                            "predicate",
                            "cited",
                            "exists",
                            "reproduced",
                            "fresh",
                            "schema_ok",
                        )
                    }
                    for c in (g["claims"] if g else [])
                ],
                "reasons": g["reasons"] if g else [],
                "draft_missing": missing_facts,
                "as_of": g and g["as_of"],
            },
        )
    )

    rk, rc = None, None
    subject = subject or next((x for x in claim_subject if x and not str(x).startswith("jur:")), None)
    if subject:
        try:
            rk = receipt if receipt else reliance.receipt(conn, subject, today)
            rc = reliance.recheck(conn, rk, today)
        except q.QueryError as e:
            rc = {"verdict": "missing", "say": str(e), "diff": []}
    rec_ok = bool(rc and rc["verdict"] == "same") or (rc is None and chosen == "jurisdiction")
    gate(
        "receipt",
        rec_ok,
        rc["say"] if rc else "not needed: a state overview rests on many items, so there is no single one to freeze",
    )
    steps.append(
        _step(
            7,
            "receipt",
            "Frozen and re-checked",
            "receipt",
            rec_ok,
            gates["receipt"]["why"],
            {
                "hash": rk and rk.get("hash"),
                "as_of": rk and rk.get("as_of"),
                "supports": rk and len(rk.get("supports", [])),
                "status": rk and rk.get("status"),
                "recheck": rc and {k: rc[k] for k in ("verdict", "say", "diff")},
                "from": "saved receipt" if receipt else "made now",
            },
        )
    )

    checks = align(conn, route, labels_of, queries, edges, g["claims"] if g else [], list(I.CATALOGUE[chosen].classes))
    bad = [c for c in checks if not c["ok"]]
    gate(
        "aligned",
        not bad,
        f"{len(checks)} checks, all match"
        if not bad
        else f"{len(bad)} of {len(checks)} do not match: " + "; ".join(c["what"] for c in bad[:3]),
    )
    steps.append(
        _step(
            8,
            "alignment",
            "Matches the ontology and link rules",
            "aligned",
            not bad,
            gates["aligned"]["why"],
            {"checks": checks},
        )
    )

    verdict = "answer" if all(v["passed"] for v in gates.values()) else "check_this"
    return _finish(question, steps, gates, verdict, route, probs, cal, t0, touched=ids)


def _finish(question, steps, gates, verdict, route, probs, cal, t0, touched):
    first_fail = next((k for k in GATES if k in gates and not gates[k]["passed"]), None)
    say = {
        "answer": "Answer: every gate passed.",
        "check_this": f"Check this. Did not pass: {gates[first_fail]['say']}. {NEXT[first_fail]}"
        if first_fail
        else "Check this.",
        "ask_back": route.get("ask") or NEXT["clear"],
        "out_of_scope": "Out of scope: this asks what to do, which is advice. The graph can show what changed, not what you should do.",
    }[verdict]
    steps.append(
        _step(
            len(steps) + 1,
            "verdict",
            "Verdict",
            None,
            verdict == "answer",
            say,
            {
                "verdict": verdict,
                "first_failed_gate": first_fail,
                "gates": [{"gate": k, **gates[k]} for k in GATES if k in gates],
            },
        )
    )
    body = {
        "schema": SCHEMA,
        "question": question,
        "verdict": verdict,
        "say": say,
        "intent": route["intent"],
        "probabilities": {k: round(v, 3) for k, v in probs.items()},
        "calibration": cal,
        "gates": {k: gates[k] for k in GATES if k in gates},
        "steps": steps,
        "touched": touched,
        "ms": round((time.perf_counter() - t0) * 1000, 1),
    }
    body["id"] = (
        "trace:" + hashlib.sha256(json.dumps([question, steps], sort_keys=True, default=str).encode()).hexdigest()[:16]
    )
    return json.loads(json.dumps(body, default=str))


# ----------------------------------------------------------------------------------------------------------------- store
SAVE = """
MERGE (s:Session {id: $session})
CREATE (s)-[:HAS_CALL {ts: $ts, tokens: 0}]->
       (c:ToolCall {id: $id, session: $session, seq: $seq, name: 'sovctx_trace', ask: $question, status: 'read',
                    rows: size($touched), verdict: $verdict, trace_id: $trace, intent: $intent})
MERGE (tl:Tool {name: 'sovctx_trace'}) ON CREATE SET tl.id = 'tool:sovctx_trace'
CREATE (c)-[:CALLED]->(tl)
WITH c
UNWIND $steps AS st
CREATE (c)-[:HAS_STEP {n: st.n}]->(:TraceStep {id: $trace + ':' + toString(st.n), n: st.n, kind: st.kind, title: st.title,
        gate: st.gate, passed: st.passed, why: st.why, data: st.data})
WITH DISTINCT c
UNWIND $touched AS tid
MATCH (n {id: tid})
MERGE (c)-[:TOUCHED]->(n)
RETURN count(*) AS linked
"""


def save(conn, t: dict, session: str) -> dict:
    """Write the trace on the session's ToolCall records (agent working copy only)."""
    from sovctx import trace as T

    seq = T.next_seq(conn, session)
    steps = [
        {**s, "data": json.dumps(s["data"], default=str)[:20000]} for s in t["steps"]
    ]  # a step with no gate stores no gate
    conn.execute(
        SAVE,
        {
            "session": session,
            "ts": int(dt.datetime.now(dt.UTC).timestamp() * 1000),
            "id": f"call:{session}:{seq}",
            "seq": seq,
            "question": t["question"],
            "touched": t["touched"] or [],
            "verdict": t["verdict"],
            "trace": t["id"],
            "intent": t["intent"],
            "steps": steps,
        },
    )
    return {"call": f"call:{session}:{seq}", "steps": len(steps)}


def load_saved(conn, session: str, n: int = 5) -> list[dict]:
    rows = q.run(
        conn,
        "MATCH (:Session {id: $s})-[h:HAS_CALL]->(c:ToolCall {name: 'sovctx_trace'}) "
        "RETURN c.id AS call, c.ask AS question, c.verdict AS verdict, c.trace_id AS trace, "
        "COLLECT { MATCH (c)-[:HAS_STEP]->(t:TraceStep) RETURN {n: t.n, kind: t.kind, gate: t.gate, passed: t.passed, why: t.why} AS x ORDER BY t.n } AS steps "
        "ORDER BY h.ts DESC LIMIT $n",
        {"s": session, "n": int(n)},
    )["rows"]
    return rows


# ----------------------------------------------------------------------------------------------------------- json-render
def spec(t: dict) -> dict:
    """The trace as a json-render spec (same element catalog as sovctx.render): one note, a gate table, the rubric, the route."""
    from sovctx import render as Rn

    b = Rn.Builder("trace")
    doc = b.add("ql:doc")
    note = b.add("ql:note", {}, doc, ref=t["id"])
    Rn._para(b, note, t["question"][:160], "h1", "heading")
    Rn._para(b, note, t["say"])
    gates = b.add(
        "ui:group",
        {"title": "Gates", "description": "each must pass for an Answer", "entity": "gate"},
        note,
        slot="body",
    )
    b.add(
        "ui:table",
        {
            "columns": ["gate", "result", "why"],
            "rows": [
                {"gate": g["say"], "result": "pass" if g["passed"] else "did not pass", "why": g["why"]}
                for g in t["gates"].values()
            ],
        },
        gates,
        slot="body",
    )
    route = next((s for s in t["steps"] if s["kind"] == "route"), None)
    if route:
        g = b.add(
            "ui:group",
            {"title": "Kind of question", "description": t["calibration"]["say"], "entity": "intent"},
            note,
            slot="body",
        )
        b.add(
            "ui:breakdown",
            {
                "metric": "p",
                "by": "intent",
                "rows": [{"intent": c["intent"], "p": c["p"]} for c in route["data"]["candidates"]],
            },
            g,
            slot="body",
        )
    badge = next((s for s in t["steps"] if s["kind"] == "badge"), None)
    if badge and badge["data"].get("rubric"):
        g = b.add(
            "ui:group",
            {
                "title": "Trust badge rubric",
                "description": f"pass mark {badge['data']['pass_mark']}",
                "entity": "criterion",
            },
            note,
            slot="body",
        )
        b.add(
            "ui:kpis",
            {
                "metrics": [
                    {"label": r["criterion"], "value": r["points"], "of": r["weight"]} for r in badge["data"]["rubric"]
                ]
            },
            g,
            slot="body",
        )
    steps = b.add("ui:group", {"title": "Steps", "entity": "step"}, note, slot="evidence")
    b.add(
        "ui:table",
        {
            "columns": ["n", "step", "result", "why"],
            "rows": [
                {
                    "n": s["n"],
                    "step": s["title"],
                    "result": "" if s["passed"] is None else ("pass" if s["passed"] else "did not pass"),
                    "why": s["why"],
                }
                for s in t["steps"]
            ],
        },
        steps,
        slot="body",
    )
    Rn._para(b, note, "Reliance and risk signal only. Not legal, investment, tax or medical advice.", "text", "footer")
    out = b.spec(doc)
    out["problems"] = Rn.validate(out)
    return out


def main(argv=None):
    import argparse

    from sovctx.db import open_store

    ap = argparse.ArgumentParser(
        description="Trace one answer end to end: route, plan, evidence, gates, Trust badge, receipt, alignment."
    )
    ap.add_argument("question")
    ap.add_argument("--draft")
    ap.add_argument("--db", default=str(ROOT / "store" / "sovctx.rl"))
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--today")
    a = ap.parse_args(argv)
    with open_store(a.db, read_only=True) as conn:
        t = build(conn, a.question, a.draft, today=a.today)
    if a.json:
        print(json.dumps(t, indent=1))
    else:
        print(t["say"])
        for s in t["steps"]:
            mark = " " if s["passed"] is None else ("PASS" if s["passed"] else "FAIL")
            print(f"{s['n']:>2} {mark:4} {s['title']}: {s['why']}")
    return 0 if t["verdict"] == "answer" else 3


if __name__ == "__main__":
    raise SystemExit(main())
