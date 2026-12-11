"""Intent alignment: question -> intent + slots -> plan (a code-mode program over `g`) -> answer -> verify the answer covers the intent.

Closed catalogue. Each intent names the ontology classes it reads (ontology/sovctx.jsonld), the slots it needs, the answer fields that
must be present, and its plan. `verify` is deterministic: required fields, cited ids exist, staleness stated for every cited provision,
and the answer is about the entity that was asked about. `verify_text` checks a model's prose against the computed facts.
A flag means "re-check this", not "this is wrong"; out_of_scope questions get the notice, not a graph answer.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from sovctx import queries as q

from .graphapi import GraphAPI

NOTICE = "This tool tracks whether sources have changed since they were relied on. It does not give legal, financial or medical advice; ask a licensed professional what to do."

STATES = {
    "alabama": "AL",
    "alaska": "AK",
    "arizona": "AZ",
    "arkansas": "AR",
    "california": "CA",
    "colorado": "CO",
    "connecticut": "CT",
    "delaware": "DE",
    "florida": "FL",
    "georgia": "GA",
    "hawaii": "HI",
    "idaho": "ID",
    "illinois": "IL",
    "indiana": "IN",
    "iowa": "IA",
    "kansas": "KS",
    "kentucky": "KY",
    "louisiana": "LA",
    "maine": "ME",
    "maryland": "MD",
    "massachusetts": "MA",
    "michigan": "MI",
    "minnesota": "MN",
    "mississippi": "MS",
    "missouri": "MO",
    "montana": "MT",
    "nebraska": "NE",
    "nevada": "NV",
    "new hampshire": "NH",
    "new jersey": "NJ",
    "new mexico": "NM",
    "new york": "NY",
    "north carolina": "NC",
    "north dakota": "ND",
    "ohio": "OH",
    "oklahoma": "OK",
    "oregon": "OR",
    "pennsylvania": "PA",
    "rhode island": "RI",
    "south carolina": "SC",
    "south dakota": "SD",
    "tennessee": "TN",
    "texas": "TX",
    "utah": "UT",
    "vermont": "VT",
    "virginia": "VA",
    "washington": "WA",
    "west virginia": "WV",
    "wisconsin": "WI",
    "wyoming": "WY",
    "district of columbia": "DC",
}


@dataclass(frozen=True)
class Intent:
    name: str
    classes: tuple  # ontology classes read
    slots: tuple  # required slots
    fields: tuple  # required answer fields
    plan: str  # code-mode program; {slot} placeholders are filled with repr() values
    cues: str  # regex of cue words


CATALOGUE = {
    i.name: i
    for i in (
        Intent(
            "out_of_scope",
            (),
            (),
            ("notice",),
            "",
            r"\b(your (honest )?pick|should (i|we) form|should (i|we) (sue|file|sign|settle|appeal|pay|move|accept|plead|do|go|put|invest|buy|sell|refinance|take|quit|hire|fire|borrow)|my (savings|money|car loan|debt|retirement|mortgage)|can i (sue|evict|break|get|win)|do i have a case|what (should|do) i do|is it legal for me|advise me|my (landlord|lawyer|attorney|case|lease|employer)|help me (file|sue|win)|file (a|my) (claim|suit|lawsuit))\b",
        ),
        Intent(
            "as_of",
            ("Statute", "Opinion", "Event"),
            ("statute", "date"),
            ("statute", "date", "decisions_in_scope", "outdated_by_then", "amendments_after_date", "last_amended"),
            "s={statute!r}\nr=g.as_of(s,{date!r})\nr['statute']=s\nr['date']=r.pop('as_of')\nr['last_amended']=g.last_amended(s)\nr",
            r"\b(as of|on|by|at the time|back in)\b",
        ),
        Intent(
            "what_changed",
            ("Statute", "Event", "Opinion"),
            ("statute",),
            ("statute", "events", "last_amended", "decisions_outdated"),
            "s={statute!r}\nev=g.timeline(s)\n{{'statute':s,'events':[e['at'] for e in ev],'last_amended':ev[-1]['at'] if ev else None,'decisions_outdated':sum(e['decisions_outdated'] for e in ev)}}",
            r"\b(amend\w*|chang\w*|history|timeline|revis\w*|updated?|new version|edits?)\b",
        ),
        Intent(
            "forecast",
            ("Statute", "Event"),
            ("statute",),
            ("statute", "months", "probability", "dependents", "model_note", "last_amended"),
            "s={statute!r}\nf=g.forecast(s,{months!r})\n{{'statute':s,'months':{months!r},'probability':f['p_amended_within']['probability'],'dependents':f['dependents'],'would_flip':f['would_flip'],'model_note':f['model'],'last_amended':f['last']}}",
            r"\b(likely|likelihood|chances?|odds|gets? (changed|amended)|before next|pending|rewrite coming|bills?|expect\w* .{0,20}(change|amend)|probab\w*|forecast|predict\w*|will .{0,30}(change|be amended)|next (year|\d+ months))\b",
        ),
        Intent(
            "blast_radius",
            ("Statute", "Opinion", "Rule", "Recommendation"),
            ("statute",),
            ("statute", "dependents_total", "by_domain", "flagged_dependents", "last_amended"),
            "s={statute!r}\nd=g.dependents(s)\nbd={{}}\nfor x in d:\n    bd[x['domain']]=bd.get(x['domain'],0)+1\n"
            "fl=[x['id'] for x in d if g.stale_support(x['id'])]\n"
            "{{'statute':s,'dependents_total':len(d),'by_domain':bd,'flagged_dependents':fl[:20],'flagged_total':len(fl),'last_amended':g.last_amended(s)}}",
            r"\b(depend\w*|cross-?referenc\w*|lean(s|ing)? on|hinges? on|would break|be affected|affected if|references? it|affect\w*|impact\w*|blast|downstream|who relies|what relies|rests? on( it)?|relying on|ripple)\b",
        ),
        Intent(
            "good_law",
            ("Opinion", "Statute", "Event", "Disposition"),
            ("subject",),
            ("subject", "verdict", "supports", "evidence"),
            "x={subject!r}\nif x.startswith('statute:'):\n    d=g.dependents(x)\n    fl=[y['id'] for y in d if g.stale_support(y['id'])]\n"
            "    result={{'subject':x,'verdict':'amended-since-reliance' if fl else 'no-stale-dependents','supports':[{{'id':x,'last_amended':g.last_amended(x),'stale':bool(fl)}}],'evidence':fl[:10],'flagged_dependents':len(fl)}}\n"
            "else:\n    st={{s['support']:s['reason'] for s in g.stale_support(x)}}\n    sup=[r for r in g.rests_on(x) if r['id'].startswith('statute:') and r['hops']==1]\n"
            "    result={{'subject':x,'text':g.node(x)['text'],'verdict':'lost-footing' if st else 'no-stale-support','supports':[{{'id':r['id'],'last_amended':g.last_amended(r['id']),'stale':r['id'] in st,'reason':st.get(r['id'])}} for r in sup],'evidence':sorted(st)}}",
            r"\b(good law|still (good|valid|hold|apply|applies|stand)|rely on|cite|citing|outdated|stale|footing|safe to|lost|overtaken|superseded|why .{0,40}flag\w*)\b",
        ),
        Intent(
            "review_queue",
            ("Disposition", "Statute", "Opinion"),
            (),
            ("domain", "items"),
            "t=g.triage({domain!r},{limit!r})\n{{'domain':{domain!r},'items':[{{'root_cause':x['root_cause'],'flags':x['flags'],'last_change':x['last_change'],'action':x['action']}} for x in t]}}",
            r"\b(review\w* first|look at first|first among|tackle first|priority order|rank\w*|priorit\w*|triage|agenda|queue|what should (i|we) (check|review|look at)|where (do|should) (i|we) start|root causes?|most urgent|worst)\b",
        ),
        Intent(
            "jurisdiction",
            ("Jurisdiction", "Opinion", "Statute"),
            ("state",),
            ("state", "decisions", "flagged", "statutes"),
            "r=[j for j in g.jurisdictions() if j['state']=={state!r}]\nr[0] if r else {{'state':{state!r},'decisions':0,'flagged':0,'statutes':0}}",
            r"\b(state|jurisdiction|exposed|exposure|how (many|much)|count|share|overview|across)\b",
        ),
    )
}

_DATE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
_MONTHS = {
    m: i
    for i, m in enumerate(
        "january february march april may june july august september october november december".split(), 1
    )
}
_LONG_DATE = re.compile(r"\b(" + "|".join(_MONTHS) + r")\s+(\d{1,2}),?\s+((?:19|20)\d{2})\b", re.I)
_YEAR_DATE = re.compile(r"\b(?:as of|in|by|on|back in)\s+((?:19|20)\d{2})\b", re.I)
_DOM = re.compile(r"\b(health|medical|med|finance|financial|tax|law|legal)\b", re.I)
_DOMMAP = {
    "med": "health",
    "law": "law",
    "legal": "law",
    "finance": "finance",
    "financial": "finance",
    "tax": "finance",
    "health": "health",
    "medical": "health",
}
_ID = re.compile(r"\b((?:opinion|statute|rule|study|rec|guideline):[^\s,?]+(?: [^\s,?]+){0,5})")
_REPORTER = re.compile(
    r"\b(\d{1,4} (?:S\.W\.(?:2d|3d)?|P\.(?:2d|3d)?|Cal\.(?: ?App\.)?(?: ?\dth| ?\d[a-z]{1,2})?|Cal\. ?Rptr\.(?: ?\dd)?|F\.(?: ?\dd)?|U\.S\.) \d{1,5})"
)
_CASE = re.compile(r"\b([A-Z][\w.'&-]*(?: [A-Z][\w.'&-]*){0,6} v\. [A-Z][\w.'&-]*(?: (?:of|[A-Z][\w.'&-]*)){0,6})")
_CITE = re.compile(
    r"((?:Tex(?:as|\.)?\s+[A-Z][a-z]+\.?(?:\s+(?:&\s+)?[A-Z][a-z]+\.?)*\s+Code|C\.?R\.?S\.?|Colo\. Rev\. Stat\.|Cal(?:ifornia|\.)?\s+[A-Z][a-z]+\.?(?:\s+(?:&\s+)?[A-Z][a-z]+\.?)*\s+Code|\d+\s+U\.?S\.?C\.?|\d+\s+C\.?F\.?R\.?)"
    r"\s*(?:§+|sec(?:tion|\.)?)?\s*\d[\w.\-]*)",
    re.I,
)


@dataclass
class Parsed:
    intent: str
    slots: dict = field(default_factory=dict)
    missing: list = field(default_factory=list)
    candidates: list = field(default_factory=list)
    why: str = ""


def _case(conn, t):
    """Opinion id from a reporter cite (52 S.W.3d 171) or a case name (Williams v. Lara); ambiguous names return candidates."""
    m = _REPORTER.search(t)
    pats = [m.group(1)] if m else []
    lr = re.search(r"\b(\d{1,4})\s+(s\.?\s?w\.?|p\.?)\s?(2d|3d)?\s+(\d{1,5})\b", t, re.I)
    if lr and not pats:
        rep = "S.W." if lr.group(2).lower().startswith("s") else "P."
        pats = [f"{lr.group(1)} {rep}{lr.group(3) or ''} {lr.group(4)}"]
    c = _CASE.search(t)
    if c and not pats:
        words = c.group(1).strip().split(" ")
        v = words.index("v.")
        pats = [" ".join(words[i:]) for i in range(0, v)]  # drop leading capitalized words ("Is Williams v. Lara")
    if not pats:
        lc = re.search(r"\b([a-z][\w'&-]*) v\.? ([a-z][\w'&-]*)", t, re.I)
        if lc:
            rows = q.run(
                conn,
                "MATCH (o:Opinion) WHERE toLower(o.text) STARTS WITH $p RETURN o.id AS id, o.text AS text ORDER BY o.id",
                {"p": f"{lc.group(1)} v. {lc.group(2)}".lower()},
                8,
            )["rows"]
            if len(rows) == 1:
                return rows[0]["id"], []
            return None, rows
    cand = []
    for pat in pats:
        rows = q.run(
            conn,
            "MATCH (o:Opinion) WHERE o.text STARTS WITH $p OR o.text CONTAINS $p RETURN o.id AS id, o.text AS text ORDER BY o.id",
            {"p": pat},
            8,
        )["rows"]
        if len(rows) == 1:
            return rows[0]["id"], []
        if rows:
            cand = rows
            break
    return None, cand


_NORM = (
    (re.compile(r"\bcolo(?:rado|\.)?\s+rev(?:ised|\.)?\s+stat(?:utes|s?\.)?", re.I), "C.R.S."),
    (re.compile(r"\bTX\.?\s+(?=[a-z]+\.?\s+code\b)", re.I), "Tex. "),
    (re.compile(r"\bCRS\s*§?\s*(?=\d)"), "C.R.S. "),
)


def normalize(text):
    for rx, rep in _NORM:
        text = rx.sub(rep, text)
    return text


def extract(conn, text):
    text = normalize(text)
    g = GraphAPI(conn)
    s, cand = {}, []
    m = _ID.search(text)
    if m:
        words = m.group(1).split(" ")
        for n in range(len(words), 0, -1):
            cid = " ".join(words[:n]).rstrip("?.,;")
            if q._exists(conn, cid):
                s["id"] = cid
                break
    c = _CITE.search(text)
    if c and "statute" not in s:
        sid = g.resolve(c.group(1).rstrip(".?,"))
        if sid:
            s["statute"] = sid
        else:
            s["unresolved_citation"] = c.group(1)
    if "statute" not in s:
        m2 = re.search(
            r"\b(tax|penal|fam(?:ily)?|prop(?:erty)?|transp(?:ortation)?|gov(?:ernment)?|bus(?:iness)?)\.? code\s*(?:section|sec\.?|§)?\s*(\d[\d.]*\d)",
            text,
            re.I,
        )
        if m2 and re.search(r"\btex(as|\.)?\b", text, re.I):
            ab = {
                "tax": "Tax",
                "penal": "Penal",
                "fam": "Fam.",
                "family": "Fam.",
                "prop": "Prop.",
                "property": "Prop.",
                "transp": "Transp.",
                "transportation": "Transp.",
                "gov": "Gov't",
                "government": "Gov't",
                "bus": "Bus. & Com.",
                "business": "Bus. & Com.",
            }[m2.group(1).lower()]
            sid = g.resolve(f"Tex. {ab} Code § {m2.group(2)}")
            if sid:
                s["statute"] = sid
                s.pop("unresolved_citation", None)
    if s.get("id", "").startswith("statute:"):
        s["statute"] = s["id"]
    oid, cand = (s["id"], []) if s.get("id", "").startswith("opinion:") else _case(conn, text)
    if oid:
        s["opinion"] = oid
    ld = _LONG_DATE.search(text)
    d = _DATE.search(text) or _YEAR_DATE.search(text)
    if ld:
        s["date"] = f"{ld.group(3)}-{_MONTHS[ld.group(1).lower()]:02d}-{int(ld.group(2)):02d}"
    elif d:
        s["date"] = d.group(1) if len(d.group(1)) == 10 else f"{d.group(1)}-12-31"
    low = text.lower()
    for name, usps in STATES.items():
        if re.search(rf"\b{name}\b", low) or re.search(rf"\b{usps}\b", text) or re.match(rf"\s*{usps.lower()}\b", low):
            s["state"] = usps
            break
    dm = _DOM.search(text)
    s["domain"] = _DOMMAP[dm.group(1).lower()] if dm else None
    mo = re.search(r"\b(\d{1,2})\s*months?\b", low) or (
        re.search(r"\b(next year|12 months|a year)\b", low) and re.match(r"(12)", "12")
    )
    s["months"] = int(mo.group(1)) if mo else 12
    return s, cand


def classify(conn, text) -> Parsed:
    text = normalize(text)
    s, cand = extract(conn, text)
    low = text.lower()

    def cue(n):
        return re.search(CATALOGUE[n].cues, low) is not None

    if cue("out_of_scope"):
        return Parsed("out_of_scope", {}, why="asks what to do; advice is out of scope")
    prov = s.get("statute")
    subj = s.get("opinion") or prov
    if s.get("date") and prov and not cue("forecast"):
        name = "as_of"
    elif cue("blast_radius") and re.search(r"\bif\b", low) and not s.get("opinion"):
        name = "blast_radius"  # "if X changes, what is affected" is about reach, not odds
    elif cue("forecast"):
        name = "forecast"
    elif cue("blast_radius") and not s.get("opinion"):
        name = "blast_radius"
    elif cue("good_law") or (s.get("opinion") and not cue("what_changed")):
        name = "good_law"
    elif cue("what_changed"):
        name = "what_changed"
    elif cue("review_queue"):
        name = "review_queue"
    elif s.get("state") and cue("jurisdiction"):
        name = "jurisdiction"
    elif prov:
        name = "what_changed"
    else:
        return Parsed("unclear", s, missing=["question type"], candidates=cand, why="no intent cue matched")
    slots = {
        "statute": prov,
        "date": s.get("date"),
        "months": s.get("months", 12),
        "subject": subj,
        "state": s.get("state"),
        "domain": s.get("domain") or "law",
        "limit": 5,
    }
    need = [k for k in CATALOGUE[name].slots if not slots.get(k)]
    if need:
        hint = "statute" if "statute" in need or ("subject" in need and s.get("unresolved_citation")) else need[0]
        return Parsed(
            "unclear",
            slots,
            missing=need,
            candidates=cand,
            why=f"{name} needs {hint}"
            + (f"; could not resolve {s['unresolved_citation']!r}" if s.get("unresolved_citation") else ""),
        )
    return Parsed(name, slots, why=f"cue for {name}; slots {', '.join(k for k in CATALOGUE[name].slots) or 'none'}")


def plan(p: Parsed) -> str:
    return CATALOGUE[p.intent].plan.format(**{k: v for k, v in p.slots.items()})


def execute(conn, program: str):
    """Run a trusted plan template in-process (same API the sandbox binds)."""
    import ast

    tree = ast.parse(program)
    last = ast.Expression(tree.body.pop().value) if tree.body and isinstance(tree.body[-1], ast.Expr) else None
    env = {"g": GraphAPI(conn)}
    exec(compile(tree, "<plan>", "exec"), env)  # plan templates are catalogue code, filled with repr() slot values
    return eval(compile(last, "<plan>", "eval"), env) if last else env.get("result")


_IDV = re.compile(r"^(statute|opinion|rule|study|rec|guideline|event):")


def _ids(x, out):
    if isinstance(x, str) and _IDV.match(x):
        out.add(x)
    elif isinstance(x, dict):
        for v in x.values():
            _ids(v, out)
    elif isinstance(x, list):
        for v in x:
            _ids(v, out)
    return out


def verify(conn, p: Parsed, answer) -> list[str]:
    """Problems with an answer for this intent; [] means aligned."""
    if p.intent == "unclear":
        return (
            []
            if not answer or "ask" in (answer or {})
            else ["unclear question answered without asking for " + ",".join(p.missing)]
        )
    it = CATALOGUE[p.intent]
    if not isinstance(answer, dict):
        return ["answer is not a structured object"]
    probs = [f"missing: {f}" for f in it.fields if answer.get(f) is None]
    if p.intent == "out_of_scope":
        return probs + (["out_of_scope answer contains graph facts"] if len(answer) > 1 else [])
    ids = sorted(_ids(answer, set()))
    if ids:
        found = {
            r["id"]
            for r in q.run(conn, "MATCH (n) WHERE n.id IN $ids RETURN n.id AS id", {"ids": ids}, len(ids) + 1)["rows"]
        }
        probs += [f"cites unknown id: {i}" for i in ids if i not in found]
    for k in ("statute", "subject", "state", "domain"):
        if k in it.fields and p.slots.get(k) and answer.get(k) != p.slots[k]:
            probs.append(f"off-target: {k} is {answer.get(k)!r}, question asked about {p.slots[k]!r}")
    if p.intent == "as_of" and answer.get("date") != p.slots.get("date"):
        probs.append(f"off-target: date {answer.get('date')!r} != {p.slots.get('date')!r}")
    for sup in answer.get("supports") or []:
        if (
            isinstance(sup, dict)
            and str(sup.get("id", "")).startswith("statute:")
            and ("last_amended" not in sup or "stale" not in sup)
        ):
            probs.append(f"staleness not stated for {sup.get('id')}")
    if p.intent == "review_queue":
        probs += [
            f"item {i} lacks action or last_change"
            for i, x in enumerate(answer.get("items") or [])
            if not x.get("action") or "last_change" not in x
        ]
    return probs


def facts(p: Parsed, answer) -> dict:
    """Facts a prose answer must state, derived from the verified structured answer."""
    if p.intent in ("unclear", "out_of_scope") or not isinstance(answer, dict):
        return {}
    f = {}
    sid = answer.get("statute") or (
        answer.get("subject") if str(answer.get("subject", "")).startswith("statute:") else None
    )
    if sid:
        f["provision"] = sid.split(":", 1)[1].split("§")[-1].strip()
    if answer.get("last_amended"):
        f["last_amended_year"] = str(answer["last_amended"])[:4]
    if p.intent == "good_law":
        f["verdict"] = answer["verdict"]
        st = [s for s in answer.get("supports", []) if s.get("stale")]
        if st:
            f["stale_provision"] = st[0]["id"].split("§")[-1].strip()
            f["last_amended_year"] = str(st[0].get("last_amended") or "")[:4] or None
    if p.intent == "forecast":
        f["probability"] = answer["probability"]
    if p.intent == "blast_radius":
        f["count"] = answer["dependents_total"]
    if p.intent == "as_of":
        f["count"] = answer["outdated_by_then"]
    if p.intent == "what_changed":
        f["count"] = len(answer["events"])
    if p.intent == "jurisdiction":
        f["count"] = answer["flagged"]
    if p.intent == "review_queue" and answer.get("items"):
        f["provision"] = answer["items"][0]["root_cause"].split("§")[-1].strip()
    return {k: v for k, v in f.items() if v not in (None, "")}


_STALE_WORDS = re.compile(r"\b(amended|stale|changed|outdated|lost (its )?footing|re-?check|re-?verify)\b", re.I)
_OK_WORDS = re.compile(
    r"\b(no (stale|amendment|change)|not (flagged|amended|stale)|still current|unchanged|no recorded)\b", re.I
)


def verify_text(fx: dict, text: str) -> list[str]:
    """Which required facts a prose answer fails to state."""
    t = text or ""
    miss = []
    for k in ("provision", "stale_provision", "last_amended_year"):
        if fx.get(k) and fx[k] not in t:
            miss.append(f"{k} {fx[k]}")
    if "count" in fx and not re.search(rf"\b{fx['count']}\b", t):
        miss.append(f"count {fx['count']}")
    if "probability" in fx:
        p = fx["probability"]
        if not any(s in t for s in {f"{p}", f"{p:.2f}", f"{round(p * 100)}%", f"{p * 100:.1f}%"}):
            miss.append(f"probability {p}")
    if "verdict" in fx:
        want = _OK_WORDS if fx["verdict"].startswith("no-") else _STALE_WORDS
        if not want.search(t):
            miss.append(f"verdict {fx['verdict']}")
    return miss


def ask(conn, text: str) -> dict:
    """Full loop. Returns intent, slots, plan, answer, problems (verify), facts for prose checking."""
    p = classify(conn, text)
    out = {"intent": p.intent, "why": p.why, "slots": {k: v for k, v in p.slots.items() if v not in (None, "")}}
    if p.intent == "out_of_scope":
        ans = {"notice": NOTICE}
    elif p.intent == "unclear":
        ans = {
            "ask": f"Which {' and '.join(p.missing)}? "
            + (
                "Candidates: " + "; ".join(c["text"] for c in p.candidates[:5])
                if p.candidates
                else "Name a provision (e.g. 'Tex. Tax Code § 151.052') or a case."
            ),
            "candidates": p.candidates[:5],
        }
    else:
        prog = plan(p)
        out["plan"] = prog
        try:
            ans = execute(conn, prog)
        except q.QueryError as e:
            ans = {"error": str(e), "hint": e.hint}
    out["answer"] = ans
    out["problems"] = verify(conn, p, ans)
    out["aligned"] = not out["problems"]
    out["facts"] = facts(p, ans)
    return json.loads(json.dumps(out, default=str))
