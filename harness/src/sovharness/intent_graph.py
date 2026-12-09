"""Intents live in the graph: routing, helpers and the page's just-in-time popups all read the same nodes.

    (:Intent)<-[:SELECTS]-(:IntentRule {priority, need_cue, need_slots, forbid_slots, forbid_cues, need_regex})
    (:Intent)-[:OPENS]->(:View {hash})            which page view answers it (deep link)
    (:Intent)-[:SHOWS]->(:Helper {title, body, action})   the popup / assistant card, in plain words
    (:Intent)-[:PLANS]->(:Query {kind: 'intent-plan', text})   the code-mode program (query memory can find and reuse it)
    (:Intent)-[:READS]->(:Concept {label})        the node labels it reads; linked only if the store has that label

Build once:   python3 -m sovharness.intent_graph install --db store/sovctx.rl
Route fast:   r = Router(conn); r.route("Is C.R.S. 39-1-107 still good law?")
              -> {intent, slots, view, hash, helper, plan_query, missing, why, ms}
Router loads every rule, cue and helper in one pass, compiles the cue regexes once and keeps them in process (cached per
facts version), so routing costs one entity extraction plus a few regex tests. If the store has no Intent nodes yet it
uses the in-code catalogue and says so (source = "catalogue"), so nothing breaks before install.
Parity: tests check the graph router picks the same intent as intent.classify on every question set.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass

from . import intent as I

# Decision list, in priority order. Same logic as intent.classify, as data. Slots: statute, opinion, date, state.
RULES = (
    dict(intent="out_of_scope", need_cue="out_of_scope"),
    dict(intent="as_of", need_slots=["date", "statute"], forbid_cues=["forecast"]),
    dict(intent="blast_radius", need_cue="blast_radius", need_regex=r"\bif\b", forbid_slots=["opinion"]),
    dict(intent="forecast", need_cue="forecast"),
    dict(intent="blast_radius", need_cue="blast_radius", forbid_slots=["opinion"]),
    dict(intent="good_law", need_cue="good_law"),
    dict(intent="good_law", need_slots=["opinion"], forbid_cues=["what_changed"]),
    dict(intent="what_changed", need_cue="what_changed"),
    dict(intent="review_queue", need_cue="review_queue"),
    dict(intent="jurisdiction", need_cue="jurisdiction", need_slots=["state"]),
    dict(intent="what_changed", need_slots=["statute"]),
)
# View ids are the page's own (APPS / GROUPS keys in explorer/standalone.html); hash = deep link.
VIEWS = {
    "why": ("Review: why is this flagged", "#why"),
    "timeline": ("Timeline", "#timeline"),
    "paths": ("Paths", "#paths"),
    "map": ("Map", "#map"),
    "graph": ("Graph explorer", "#graph"),
    "chat": ("Chat", "#chat"),
}
WIRING = {  # intent -> (view, helper title, helper body, action label). Shared words: Flag, Root cause, Trust badge, Check this, As of.
    "good_law": (
        "why",
        "Is it still reliable?",
        "Shows each law this decision rests on, the date it last changed, and a Flag if it changed after the decision. A Flag means Check this, not wrong.",
        "Show why",
    ),
    "what_changed": (
        "timeline",
        "What changed and when",
        "Lists every amendment with its date and how exact that date is, newest first, As of the data date.",
        "Open timeline",
    ),
    "blast_radius": (
        "paths",
        "What would this affect?",
        "Follows the links back from this law to every decision, rule or form that rests on it, with the number of steps.",
        "Show reach",
    ),
    "as_of": (
        "timeline",
        "As of a date",
        "Shows the law as it stood on that date: which amendments had happened and which had not.",
        "Set the date",
    ),
    "review_queue": (
        "why",
        "What to check first",
        "Groups Flags by Root cause so one fix clears many. Biggest groups first.",
        "Open review queue",
    ),
    "forecast": (
        "timeline",
        "Likely to change soon?",
        "A simple estimate from how often this law changed before. Not a prediction of any vote.",
        "Show history",
    ),
    "jurisdiction": (
        "map",
        "This state's picture",
        "Counts Flags by state and county on the map, As of the data date.",
        "Open map",
    ),
    "out_of_scope": (
        "chat",
        "This needs a lawyer or adviser",
        "This tool shows what changed in public law and data. It cannot tell you what to do in your situation.",
        "Ask something else",
    ),
}


# Generative UI: each intent composes its answer from parts. ui = a component in ontology/ui-catalog.json, template = an id in
# ontology/query-templates.json, slots fill the template ("$name" reads the routed slot), open = a page view for the full version.
COMPOSE = {
    "good_law": [
        dict(ui="Table", template="supports-of", slots={"id": "$subject", "n": 8}, title="What it rests on"),
        dict(ui="Button", open="why", label="Open the review"),
    ],
    "what_changed": [
        dict(
            ui="Table", template="timeline-of", slots={"statute": "$statute", "n": 8}, title="Amendments, newest first"
        ),
        dict(ui="Button", open="timeline", label="Open the timeline"),
    ],
    "blast_radius": [
        dict(ui="Table", template="rests-on", slots={"id": "$statute", "hops": 3, "n": 8}, title="What rests on it"),
        dict(ui="Button", open="paths", label="Open the paths"),
    ],
    "as_of": [
        dict(
            ui="Table",
            template="as-of",
            slots={"statute": "$statute", "on": "$date", "n": 8},
            title="Decisions in scope on that date",
        ),
        dict(ui="Button", open="timeline", label="Open the timeline"),
    ],
    "review_queue": [
        dict(ui="Table", template="stale-support", slots={"domain": "$domain", "n": 8}, title="What to check first"),
        dict(ui="Button", open="why", label="Open the review queue"),
    ],
    "forecast": [
        dict(
            ui="Callout",
            text="A simple estimate from how often this law changed before. It is not a prediction of any vote.",
        ),
        dict(ui="Table", template="timeline-of", slots={"statute": "$statute", "n": 8}, title="Its history so far"),
        dict(ui="Button", open="timeline", label="Open the timeline"),
    ],
    "jurisdiction": [
        dict(
            ui="Table",
            template="latest-decisions",
            slots={"jurisdiction": "$state", "n": 8},
            title="Latest decisions in that state",
        ),
        dict(ui="Button", open="map", label="Open the map"),
    ],
    "out_of_scope": [
        dict(
            ui="Callout",
            text="This tool shows what changed in public law and data. For advice on your situation, ask a lawyer or adviser.",
        )
    ],
}
ASK_BACK = {
    "statute": "Which law? For example C.R.S. 39-1-107.",
    "subject": "Which law or court decision?",
    "date": "As of which date?",
    "state": "Which state?",
    "question type": "What do you want to know: still reliable, what changed, or what it affects?",
}
EXAMPLES = (
    "What changed in C.R.S. 5-12-102?",
    "What would break if C.R.S. 5-12-102 changed?",
    "Is Munoz v. American Family still good law?",
    "What to review first?",
)


def spec() -> dict:
    """Everything the page needs to route and compose without Python: rules, cues, wiring, parts. Written to ontology/intents.json."""
    return {
        "version": 1,
        "rules": [{**r, "priority": k} for k, r in enumerate(RULES)],
        "intents": {
            n: {"cues": it.cues, "slots": list(it.slots), "reads": list(it.classes)} for n, it in I.CATALOGUE.items()
        },
        "wiring": {
            n: {"view": w[0], "hash": VIEWS[w[0]][1], "title": w[1], "body": w[2], "action": w[3]}
            for n, w in WIRING.items()
        },
        "compose": COMPOSE,
        "ask_back": ASK_BACK,
        "examples": list(EXAMPLES),
    }


def install(conn) -> dict:
    """Write the intent graph (idempotent MERGE). Returns counts."""
    from sovctx import queries as q

    labels = {r["l"] for r in q.run(conn, "MATCH (n) RETURN DISTINCT labels(n)[0] AS l", {}, 500)["rows"]}
    n = {"intents": 0, "rules": 0, "views": 0, "helpers": 0, "plans": 0, "concepts": 0}
    for vid, (name, h) in VIEWS.items():
        conn.execute(
            "MERGE (v:View {id: $id}) SET v.name = $name, v.hash = $h, v.domain = 'meta'",
            {"id": f"view:{vid}", "name": name, "h": h},
        )
        n["views"] += 1
    for name, it in I.CATALOGUE.items():
        conn.execute(
            "MERGE (i:Intent {id: $id}) SET i.name = $name, i.cues = $cues, i.slots = $slots, i.fields = $fields, i.domain = 'meta'",
            {"id": f"intent:{name}", "name": name, "cues": it.cues, "slots": list(it.slots), "fields": list(it.fields)},
        )
        n["intents"] += 1
        if it.plan:
            conn.execute(
                "MERGE (x:Query {id: $q}) SET x.kind = 'intent-plan', x.intent = $name, x.text = $text, x.description = $d, x.author = 'catalogue', "
                "x.uses = coalesce(x.uses, 0) WITH x MATCH (i:Intent {id: $id}) MERGE (i)-[:PLANS]->(x)",
                {
                    "q": f"query:intent:{name}",
                    "name": name,
                    "text": it.plan,
                    "d": f"plan for {name}",
                    "id": f"intent:{name}",
                },
            )
            n["plans"] += 1
        for c in it.classes:
            if c in labels:
                conn.execute(
                    "MERGE (k:Concept {id: $k}) SET k.label = $c, k.domain = 'meta' WITH k MATCH (i:Intent {id: $id}) MERGE (i)-[:READS]->(k)",
                    {"k": f"concept:{c}", "c": c, "id": f"intent:{name}"},
                )
                n["concepts"] += 1
        if name in WIRING:
            v, title, body, action = WIRING[name]
            conn.execute(
                "MERGE (h:Helper {id: $h}) SET h.title = $t, h.body = $b, h.action = $a, h.domain = 'meta' "
                "WITH h MATCH (i:Intent {id: $id}), (v:View {id: $v}) MERGE (i)-[:SHOWS]->(h) MERGE (i)-[:OPENS]->(v)",
                {"h": f"helper:{name}", "t": title, "b": body, "a": action, "id": f"intent:{name}", "v": f"view:{v}"},
            )
            n["helpers"] += 1
    for name, parts in COMPOSE.items():
        for k, pt in enumerate(parts):
            conn.execute(
                "MERGE (p:Part {id: $id}) SET p.ui = $ui, p.template = $t, p.slots = $s, p.open = $o, p.domain = 'meta' "
                "WITH p MATCH (i:Intent {id: $i}) MERGE (i)-[c:COMPOSES]->(p) SET c.pos = $k",
                {
                    "id": f"part:{name}:{k}",
                    "ui": pt["ui"],
                    "t": pt.get("template", ""),
                    "s": json.dumps(pt.get("slots", {})),
                    "o": pt.get("open", ""),
                    "i": f"intent:{name}",
                    "k": k,
                },
            )
            n["parts"] = n.get("parts", 0) + 1
    for k, r in enumerate(RULES):
        conn.execute(
            "MERGE (r:IntentRule {id: $id}) SET r.priority = $p, r.need_cue = $nc, r.need_slots = $ns, r.forbid_slots = $fs, "
            "r.forbid_cues = $fc, r.need_regex = $rx, r.domain = 'meta' WITH r MATCH (i:Intent {id: $i}) MERGE (r)-[:SELECTS]->(i)",
            {
                "id": f"rule:{k:02d}",
                "p": k,
                "nc": r.get("need_cue", ""),
                "ns": r.get("need_slots", []),
                "fs": r.get("forbid_slots", []),
                "fc": r.get("forbid_cues", []),
                "rx": r.get("need_regex", ""),
                "i": f"intent:{r['intent']}",
            },
        )
        n["rules"] += 1
    return n


@dataclass
class Compiled:
    rules: list
    cues: dict
    wiring: dict
    source: str
    load_ms: float


_CACHE: dict = {}


def load(conn) -> Compiled:
    """One read of the intent graph, compiled; cached per facts version so a data change reloads it."""
    from sovctx import queries as q

    from . import qmem

    key = qmem.facts_version(conn)
    if key in _CACHE:
        return _CACHE[key]
    t0 = time.perf_counter()
    rows = q.run(
        conn,
        "MATCH (r:IntentRule)-[:SELECTS]->(i:Intent) OPTIONAL MATCH (i)-[:OPENS]->(v:View) OPTIONAL MATCH (i)-[:SHOWS]->(h:Helper) "
        "OPTIONAL MATCH (i)-[:PLANS]->(x:Query) RETURN r.priority AS p, r.need_cue AS nc, r.need_slots AS ns, r.forbid_slots AS fs, "
        "r.forbid_cues AS fc, r.need_regex AS rx, i.name AS intent, v.id AS view, v.hash AS hash, h.title AS title, h.body AS body, "
        "h.action AS action, x.id AS plan ORDER BY p",
        {},
        200,
    )["rows"]
    cue_rows = q.run(conn, "MATCH (i:Intent) RETURN i.name AS n, i.cues AS c", {}, 50)["rows"]
    if rows:
        cues = {r["n"]: re.compile(r["c"]) for r in cue_rows if r["c"]}
        rules = [r for r in rows]
        wiring = {r["intent"]: {k: r[k] for k in ("view", "hash", "title", "body", "action", "plan")} for r in rows}
        src = "graph"
    else:  # not installed yet: same rules from code, labelled
        cues = {n: re.compile(it.cues) for n, it in I.CATALOGUE.items() if it.cues}
        rules = [
            {
                "p": k,
                "nc": r.get("need_cue", ""),
                "ns": r.get("need_slots", []),
                "fs": r.get("forbid_slots", []),
                "fc": r.get("forbid_cues", []),
                "rx": r.get("need_regex", ""),
                "intent": r["intent"],
            }
            for k, r in enumerate(RULES)
        ]
        wiring = {
            n: {
                "view": f"view:{w[0]}",
                "hash": VIEWS[w[0]][1],
                "title": w[1],
                "body": w[2],
                "action": w[3],
                "plan": f"query:intent:{n}",
            }
            for n, w in WIRING.items()
        }
        src = "catalogue"
    c = Compiled(rules, cues, wiring, src, round((time.perf_counter() - t0) * 1000, 2))
    for r in c.rules:
        r["_rx"] = re.compile(r["rx"]) if r.get("rx") else None
    _CACHE.clear()
    _CACHE[key] = c
    return c


class Router:
    def __init__(self, conn):
        self.conn = conn
        self.c = load(conn)

    def pick(self, low: str, s: dict):
        """Evaluate the decision list. Pure in-process work: regex tests over a few hundred characters."""
        hit = {n: rx.search(low) is not None for n, rx in self.c.cues.items()}
        present = {
            "statute": bool(s.get("statute")),
            "opinion": bool(s.get("opinion")),
            "date": bool(s.get("date")),
            "state": bool(s.get("state")),
        }
        for r in self.c.rules:
            if r["nc"] and not hit.get(r["nc"]):
                continue
            if any(not present.get(x) for x in r["ns"] or []):
                continue
            if any(present.get(x) for x in r["fs"] or []):
                continue
            if any(hit.get(x) for x in r["fc"] or []):
                continue
            if r.get("_rx") is not None and not r["_rx"].search(low):
                continue
            return r["intent"], r
        return "unclear", None

    def route(self, text: str) -> dict:
        t0 = time.perf_counter()
        norm = I.normalize(text)
        s, cand = I.extract(self.conn, norm)
        t1 = time.perf_counter()
        name, rule = self.pick(norm.lower(), s)
        t2 = time.perf_counter()
        slots = {
            "statute": s.get("statute"),
            "date": s.get("date"),
            "months": s.get("months", 12),
            "subject": s.get("opinion") or s.get("statute"),
            "state": s.get("state"),
            "domain": s.get("domain") or "law",
            "limit": 5,
        }
        leaning = name
        missing = [k for k in I.CATALOGUE[name].slots if not slots.get(k)] if name in I.CATALOGUE else ["question type"]
        if missing and name != "unclear":
            name = "unclear"  # same rule as intent.classify: an intent without its slots asks back instead of guessing
        w = self.c.wiring.get(leaning, {})
        ask_back = ASK_BACK
        return {
            "intent": name,
            "leaning": leaning if leaning != name else None,
            "ask": ask_back.get(missing[0]) if missing else None,
            "slots": {k: v for k, v in slots.items() if v is not None},
            "missing": missing,
            "candidates": cand,
            "view": w.get("view"),
            "hash": w.get("hash"),
            "helper": {k: w.get(k) for k in ("title", "body", "action")}
            if w
            else {
                "title": "Say a bit more",
                "body": "Name a law, a decision or a state, and what you want to know (still reliable, what changed, what it affects).",
                "action": "Try an example",
            },
            "plan_query": w.get("plan"),
            "rule": rule and rule["p"],
            "source": self.c.source,
            "ms": {"extract": round((t1 - t0) * 1000, 3), "route": round((t2 - t1) * 1000, 4)},
        }


def main(argv=None):
    import argparse

    from sovctx.db import open_store

    ap = argparse.ArgumentParser(description="Intent graph: install into a store, or route a question")
    ap.add_argument("cmd", choices=["install", "route"])
    ap.add_argument("--db", required=True)
    ap.add_argument("text", nargs="?")
    a = ap.parse_args(argv)
    with open_store(a.db) as c:
        out = install(c) if a.cmd == "install" else Router(c).route(a.text or "")
    print(json.dumps(out, indent=1, default=str))


if __name__ == "__main__":
    main()
