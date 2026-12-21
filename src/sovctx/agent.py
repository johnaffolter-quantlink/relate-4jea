"""Chat agent over the sovctx tools. Every answer carries the steps behind it: tool, arguments, the Cypher that ran, and a row preview.

Two modes, same output shape:
  router  no model: keyword and id rules pick one read-only tool. Deterministic, offline, always available. This is the judge path.
  model   a local OpenAI-compatible server (llama-server, Ollama, LM Studio) calls the read-only tools in a short loop.
          Loopback only unless SOVCTX_ALLOW_REMOTE=1. Env: SOVCTX_LLM_URL, SOVCTX_LLM_MODEL, SOVCTX_LLM_KEY.

Rules first, model only when needed: `chat()` runs the router before it looks for a model. When the router is confident
(see `confident`), it answers and no model is called or even probed. Every answer says `route` ("rules", "model" or
"rules (model unavailable)") and `route_why`. What goes to the model is compacted (`sovctx.compact`) and the chat history
is capped at HISTORY_CHARS.

Only read tools are exposed. Writes (review, claim, decide) stay on the explicit buttons and the MCP server.
"""

from __future__ import annotations

import json
import os
import re
import urllib.request

from . import compact as cp
from . import decide as dc
from . import lookup as lk
from . import mcp_server as M
from . import meter
from . import queries as q

READ = (
    "sovctx_domains",
    "sovctx_agenda",
    "sovctx_at_risk",
    "sovctx_why",
    "sovctx_dependents",
    "sovctx_rests_on",
    "sovctx_qpp",
    "sovctx_stale_chains",
    "sovctx_timeline",
    "sovctx_as_of",
    "sovctx_resolve",
    "sovctx_forecast",
    "sovctx_hybrid",
    "sovctx_find",
    "sovctx_explain",
    "sovctx_blast",
    "sovctx_neighbors",
)
MAX_STEPS = 5
PREVIEW_ROWS = 12
TOOL_BUDGET = 3500  # characters of compact JSON per tool result sent to the model
HISTORY_TURNS, HISTORY_CHARS, TURN_CHARS = 6, 4000, 1500  # chat history sent to the model: newest first, within budget
CANDIDATES = ("http://127.0.0.1:11434/v1", "http://127.0.0.1:8080/v1")
SYSTEM = (
    "You answer questions about a graph of decisions, rules and studies and what they rest on. Use the tools; never guess ids "
    "(call sovctx_resolve or sovctx_hybrid first). Say which change moved what, give the node ids, and say when evidence is weak. "
    "A flag means 'check this', not 'this is wrong'. Keep answers under 120 words. This is not legal, financial or medical advice."
)


class _Traced:
    """Connection proxy that records every statement a tool runs."""

    def __init__(self, conn):
        self._c, self.log = conn, []

    def execute(self, cypher, params=None, *a, **k):
        self.log.append({"cypher": " ".join(str(cypher).split()), "params": params or {}})
        return self._c.execute(cypher, params or {}, *a, **k)

    def __getattr__(self, n):
        return getattr(self._c, n)


def _rows(res):
    """Pull the main row list out of whatever shape a tool returns, for the preview table."""
    if isinstance(res, list):
        return res
    if not isinstance(res, dict):
        return [res]
    if isinstance(res.get("rows"), list):
        return res["rows"]
    if isinstance(res.get("derivations"), list) and res["derivations"]:
        return res["derivations"]
    parts = [v["rows"] for v in res.values() if isinstance(v, dict) and isinstance(v.get("rows"), list)]
    if parts:
        return max(parts, key=len)
    for v in res.values():
        if isinstance(v, list) and v and isinstance(v[0], dict):
            return v
    return [res]


def tool_defs():
    out = []
    for n in READ:
        d, props, req = M.TOOLS[n]
        out.append(
            {
                "type": "function",
                "function": {
                    "name": n,
                    "description": d,
                    "parameters": {"type": "object", "properties": props, "required": req},
                },
            }
        )
    return out


def run_tool(conn, name, args):
    """One read tool with its trace. Raises QueryError for unknown or write tools."""
    if name not in READ:
        raise q.QueryError(f"{name} is not available to the chat agent", f"read tools: {', '.join(READ)}")
    t = _Traced(conn)
    nid = args.get("id")
    if isinstance(nid, str) and nid and ":" not in nid.split(" ")[0]:  # a citation in any spelling: resolve it first
        r = q.resolve(t, nid)
        if r.get("matched"):
            args = {**args, "id": r["id"]}
    res = M.call(t, name, args)
    rows = _rows(res)
    return {
        "tool": name,
        "args": args,
        "cypher": t.log,
        "rows": rows[:PREVIEW_ROWS],
        "row_count": len(rows),
        "result": res,
    }


# ---------------------------------------------------------------- router (no model)
_ID = re.compile(r"""(?:["'`]([a-z]+:[^"'`]+)["'`]|\b([a-z]+:\S.*))""")
_TAIL = re.compile(r"\s+(?:as of|flagged|was|is|and|on|in|within|for)\b.*$|[?.,;]+$", re.I)
_DATE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
_DOM = re.compile(r"\b(law|finance|health|meta|assurance)\b", re.I)
_CITE = re.compile(r"(§|\bsec(?:tion)?\b|\bcode\b|\bU\.?S\.?C\b|\bC\.?F\.?R\b|\bC\.?R\.?S\b)", re.I)


def _find_id(conn, t):
    """A node id in the sentence. Ids may contain spaces ("statute:Tex. Tax Code § 151.051"), so shorten word by word until one exists."""
    m = _ID.search(t)
    if not m:
        return None
    raw = (m.group(1) or m.group(2)).strip()
    if m.group(2):
        raw = _TAIL.sub("", raw).strip()
    words = raw.split(" ")
    for n in range(len(words), 0, -1):
        cand = " ".join(words[:n]).rstrip("?.,;")
        if conn is None or q._exists(conn, cand):
            return cand
    return raw.split(" ")[0]


_FILLER = re.compile(
    r"\b(as of|amendments?|timeline|history|forecast|blast|radius|changed|what|when|was|the|of|for|why|flagged|depends?|on)\b|\d{4}-\d{2}-\d{2}|\?",
    re.I,
)


def _cited(conn, t):
    """A statute id from a citation written in any spelling, or None."""
    if conn is None or not _CITE.search(t):
        return None
    r = q.resolve(conn, " ".join(_FILLER.sub(" ", t).split()))
    return r.get("id") if r.get("matched") else None


def _case(conn, t):
    """A decision named by reporter citation or case name ("18 P.3d 1277", "Williams v. Lara"), or None."""
    if conn is None or not (lk.REPORTER.search(t) or lk.CASE.search(t)):
        return None
    return lk.resolve(conn, t).get("id")


def route(text, conn=None):
    """Pick one tool and arguments from the sentence. Returns (tool, args, why)."""
    t = text.strip()
    nid = _find_id(conn, t) or _cited(conn, t) or _case(conn, t)
    dom = _DOM.search(t).group(1).lower() if _DOM.search(t) else None
    low = t.lower()
    date = _DATE.search(t)
    if date and (nid or _CITE.search(t)):
        return "sovctx_as_of", {"id": nid or t, "date": date.group(1)}, "a date plus a provision: state as of that day"
    if re.search(r"\b(timeline|amend\w*|history|changed)\b", low) and (nid or _CITE.search(t)):
        return "sovctx_timeline", {"id": nid or t}, "amendments on a provision, in order"
    if re.search(r"\b(forecast|predict\w*|likely|next year|will)\b", low) and nid:
        return "sovctx_forecast", {"id": nid, "months": 12}, "rate-based forecast for a node"
    if re.search(r"\b(chains?|indirect|through fresh)\b", low):
        return "sovctx_stale_chains", {"domain": dom} if dom else {}, "stale links reached through fresh steps"
    if re.search(r"\b(paths?|hops?|reach\w*|blast|downstream|depend\w*|impact)\b", low) and nid:
        if re.search(r"\b(blast|downstream|hops?|reach\w*)\b", low):
            return "sovctx_qpp", {"id": nid, "hops": 4}, "everything within 4 hops, one path pattern"
        return "sovctx_dependents", {"id": nid}, "everything that rests on this node"
    if re.search(r"\b(rests?|relie[sd]|rely) on\b", low) and nid:
        # "what does X rest on" looks up; "which decisions rest on X" looks down.
        if re.search(r"\b(does|do|is|are|did)\b[^?]*\b(rests?|relies|rely) on\b", low):
            return "sovctx_rests_on", {"id": nid}, "what the node rests on"
        return "sovctx_dependents", {"id": nid}, "everything that rests on this node"
    if re.search(r"\bsupport\w*\b", low) and nid:
        return "sovctx_rests_on", {"id": nid}, "what the node rests on"
    if nid and re.search(
        r"\b(why|proof|explain|flagged|how sure|good law|still (?:good|stands?|valid|current))\b", low
    ):
        return "sovctx_why", {"id": nid}, "the proof behind a flag"
    if re.search(r"\b(agenda|first|priorit\w*|triage|review next|root causes?)\b", low):
        return "sovctx_agenda", {"domain": dom, "limit": 10}, "root causes to review first"
    if re.search(r"\b(at risk|stale|flag\w*|outdated|lost its footing|non-?reliab\w*|restat\w*)\b", low):
        return "sovctx_at_risk", {"domain": dom} if dom else {}, "nodes whose support changed"
    if re.search(r"\b(domains?|what is in|what's in|contains?|labels?|schema|packs?)\b", low):
        return "sovctx_domains", {}, "node counts by domain and label"
    if _CITE.search(t) and not nid:
        return "sovctx_resolve", {"text": t}, "resolve a citation in any spelling"
    if nid:
        return "sovctx_neighbors", {"id": nid}, "one hop around the node"
    return (
        "sovctx_find",
        {"text": t, "label": "Statute" if re.search(r"\bstatutes?\b", low) else "Opinion"},
        "no rule matched: full-text search joined to the graph",
    )


def _summary(step):
    n, rows = step["row_count"], step["rows"]
    head = f"{step['tool'].removeprefix('sovctx_')} returned {n} row{'s' if n != 1 else ''}."
    if not rows:
        return head + " Nothing matched. Try a node id such as `statute:...` or a domain word (law, finance, health)."
    first = rows[0]
    if isinstance(first, dict):
        bits = [f"{k}={str(v)[:50]}" for k, v in list(first.items())[:4]]
        return head + " First: " + ", ".join(bits) + "."
    return head + f" First: {str(first)[:120]}."


NO_RULE = (
    "No rule matched, so this is a plain text search; the closest matches follow and may not answer the question. "
)


def answer_router(conn, text):
    tool, args, why = route(text, conn)
    step = run_tool(conn, tool, {k: v for k, v in args.items() if v is not None})
    step["why"] = why
    note = NO_RULE if tool == "sovctx_find" else ""
    return {"mode": "router", "answer": note + _summary(step), "steps": [step]}


# A question that asks the tool to count, rank, filter, negate or compare what it returns needs more than one tool's rows:
# send it to a model. `sovctx_as_of` is the one tool whose result is a count on a date, so counts and date words pass for it.
_COUNT = re.compile(r"\b(how many|count|number of)\b", re.I)
_DATEWORD = re.compile(r"\b(before|after|since|until|between|by then)\b", re.I)
_AGGREGATE = re.compile(
    r"\b(most|largest|fewest|least|at least|among|top (?:\d+|two|three|five|ten)|which (?:two|three|four|five)|"
    r"within \d+\s*km|excluding|except|other than|only|distinct|union|and give|rank\w*|sort\w*|highest|lowest|"
    r"newest|oldest|earliest|latest|compar\w*|differ\w*|not|never|\w+n[’']t)\b",
    re.I,
)
_ID_TOOLS = {"sovctx_why", "sovctx_dependents", "sovctx_rests_on", "sovctx_qpp", "sovctx_timeline", "sovctx_as_of"}
_ID_TOOLS |= {"sovctx_forecast", "sovctx_neighbors", "sovctx_explain"}
_SCOPE_TOOLS = {"sovctx_agenda", "sovctx_at_risk", "sovctx_domains", "sovctx_stale_chains"}
_COUNTS = {"sovctx_as_of"}  # its result carries the counts a question asks for (decisions in scope, outdated by then)


def _references(conn, t):
    """How many distinct things the sentence names (typed id, reporter citation, case name, statute citation). Resolved one
    by one only when two or more are written; one that does not resolve counts as its own unknown."""
    raw = [m.group(0) for m in lk.REPORTER.finditer(t)] + [lk.case_parts(m)[2] for m in lk.CASE.finditer(t)]
    raw += [m.group(0) for m in lk.STATUTE.finditer(t)]
    typed = _find_id(conn, t) if _ID.search(t) else None
    n = len(raw) + (1 if typed else 0)
    if n < 2 or conn is None:
        return n
    ops = lk._opinions(conn)
    seen = {typed} if typed else set()
    for i, r in enumerate(raw):
        seen.add(lk.resolve(conn, r, ops).get("id") or f"?{i}")
    return len(seen)


def confident(conn, text, tool, args, step):
    """(True, why) when the router's single tool answers the question as asked, else (False, why). The test, in order:
    1. a rule matched (not the full-text fallback `sovctx_find`, not a bare `sovctx_resolve`);
    2. a tool that takes an id got one that exists in the store (typed id, statute citation, reporter citation or case name);
       a tool without an id is one of the scope tools (agenda, at risk, domains, stale chains);
    3. the tool returned at least one row and no error;
    4. the question names at most one case, statute or id (two, as in "does X rest on Y", need both resolved and joined);
    5. the question asks for no rank, filter, negation or comparison (most, among, which three, within N km, only, not,
       compare ...), and no count or date window unless the tool is `sovctx_as_of`, whose result is those counts on a date."""
    if tool in ("sovctx_find", "sovctx_resolve"):
        return False, "no rule matched the question"
    if tool in _ID_TOOLS:
        nid = args.get("id")
        if not (isinstance(nid, str) and conn is not None and q._exists(conn, nid)):
            return False, "the question names no id, citation or case found in the graph"
    elif tool not in _SCOPE_TOOLS:
        return False, f"{tool} is not on the confident list"
    if step.get("error") or not step.get("row_count"):
        return False, "the tool returned no rows"
    if _references(conn, text) > 1:
        return False, "the question names more than one case, statute or id; one tool answers about one"
    agg = _AGGREGATE.search(text) or (None if tool in _COUNTS else _COUNT.search(text) or _DATEWORD.search(text))
    if agg:
        return False, f"the question asks to {agg.group(0).lower()!r}, which one tool's rows do not answer"
    return True, f"rule {tool} with {('id ' + args['id']) if args.get('id') else 'a clear scope'}"


# ---------------------------------------------------------------- model
def endpoint():
    """First reachable OpenAI-compatible endpoint: SOVCTX_LLM_URL, else Ollama, else llama-server on loopback."""
    urls = [os.environ["SOVCTX_LLM_URL"].rstrip("/")] if os.environ.get("SOVCTX_LLM_URL") else list(CANDIDATES)
    for u in urls:
        if not dc._is_local(u) and os.environ.get("SOVCTX_ALLOW_REMOTE") != "1":
            continue
        try:
            with urllib.request.urlopen(u + "/models", timeout=0.6) as r:
                r.read(1)
            return u
        except Exception:
            continue
    return None


def status(conn=None):
    u = endpoint()
    store = None
    if conn is not None:
        n = q.run(conn, "MATCH (n) RETURN count(n) AS n", None, 1)["rows"][0]["n"]
        d = q.run(
            conn, "MATCH (n) WHERE n.domain IS NOT NULL RETURN n.domain AS d, count(*) AS n ORDER BY n DESC", None, 20
        )
        store = {"nodes": n, "domains": {r["d"]: r["n"] for r in d["rows"]}}
    return {
        "store": store,
        "mode": "model" if u else "router",
        "endpoint": u,
        "model": os.environ.get("SOVCTX_LLM_MODEL", "llama3.2") if u else None,
        "tools": list(READ),
    }


def trim_history(history, turns=HISTORY_TURNS, budget=HISTORY_CHARS, per=TURN_CHARS):
    """The newest user and assistant turns that fit `budget` characters, each cut at `per`, in their original order."""
    keep, used = [], 0
    for h in reversed([h for h in (history or []) if isinstance(h, dict) and h.get("role") in ("user", "assistant")]):
        c = str(h.get("content", ""))[:per]
        if len(keep) >= turns or used + len(c) > budget:
            break
        keep.append({"role": h["role"], "content": c})
        used += len(c)
    return keep[::-1]


def answer_model(conn, text, url, history=None):
    model = os.environ.get("SOVCTX_LLM_MODEL", "llama3.2")
    h = {"Authorization": f"Bearer {os.environ['SOVCTX_LLM_KEY']}"} if os.environ.get("SOVCTX_LLM_KEY") else {}
    msgs = [{"role": "system", "content": SYSTEM}, *trim_history(history), {"role": "user", "content": text}]
    steps = []
    for _ in range(MAX_STEPS):
        body = {"model": model, "messages": msgs, "tools": tool_defs(), "temperature": 0, "max_tokens": 400}
        with meter.timed("chat", "model-call", model=model) as mt:
            r = dc._post(url + "/chat/completions", body, h, 120)
            u = r.get("usage") or {}
            mt.update(
                tokens_in=u.get("prompt_tokens"),
                tokens_out=u.get("completion_tokens"),
                chars_in=len(json.dumps(body)),
                chars_out=len(json.dumps(r)),
            )
        m = r["choices"][0]["message"]
        calls = m.get("tool_calls") or []
        if not calls:
            return {"mode": "model", "model": model, "answer": (m.get("content") or "").strip(), "steps": steps}
        msgs.append(m)
        for c in calls:
            name = c["function"]["name"]
            try:
                args = json.loads(c["function"].get("arguments") or "{}")
                s = run_tool(conn, name, args)
                payload = cp.dumps(cp.compact(s["result"], PREVIEW_ROWS, TOOL_BUDGET))
                steps.append({k: v for k, v in s.items() if k != "result"})
            except (q.QueryError, KeyError, ValueError, TypeError) as e:
                payload = json.dumps({"error": str(e)[:300]})
                steps.append(
                    {"tool": name, "args": {}, "cypher": [], "rows": [], "row_count": 0, "error": str(e)[:300]}
                )
            msgs.append({"role": "tool", "tool_call_id": c.get("id", name), "content": payload})
    return {
        "mode": "model",
        "model": model,
        "answer": "Stopped after the step limit; the steps below show what was found.",
        "steps": steps,
    }


def chat(conn, text=None, tool=None, args=None, history=None):
    """Entry point. A structured {tool,args} call (guided action) never needs a model."""
    if tool:
        s = run_tool(conn, tool, args or {})
        s["why"] = "guided action"
        return {"mode": "action", "answer": _summary(s), "steps": [{k: v for k, v in s.items() if k != "result"}]}
    if not text or not text.strip():
        raise q.QueryError("empty question", "ask something, for example: what is at risk in law")
    try:
        rules, err = answer_router(conn, text), None  # deterministic and cheap: always first
    except q.QueryError as e:  # the rule's tool refused (an id or citation it cannot find): a model may still answer
        rules, err = None, e
    if rules is not None:
        s = rules["steps"][0]
        sure, why = confident(conn, text, s["tool"], s["args"], s)
        if sure:
            return {**rules, "route": "rules", "route_why": why}
    else:
        why = f"the rule's tool failed: {str(err)[:120]}"
    url = endpoint()  # probed only when the rules are not enough
    if not url:
        if rules is None:
            raise err
        return {**rules, "route": "rules", "route_why": f"{why}; no model configured, best rule answer shown"}
    try:
        return {**answer_model(conn, text, url, history), "route": "model", "route_why": why}
    except Exception as e:  # model down or malformed: fall back, and say so
        if rules is None:
            raise err from e
        rules["note"] = f"model unavailable ({str(e)[:80]}); answered by rules, which may not answer it as asked"
        return {**rules, "route": "rules (model unavailable)", "route_why": why}
