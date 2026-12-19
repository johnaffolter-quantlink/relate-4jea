"""Live two-agent run on finance data alignment: model-driven agents plan from the same agenda, split work, and record findings.

Task per agent: cover 3 root-cause filings that lost reliance. For each, align the 8-K Item 4.02 non-reliance notice, the filer, the
XBRL facts that lost footing, and the Exhibit 21 subsidiaries, then record one finding and publish it to the shared store.
Output is a reliance and risk signal (which reported numbers should not be relied on, and how wide the entity surface is), never a
return or trading claim.

Conditions (same model, same seeds, same tools for data):
  coord     plan_work shows who covered or holds each filing; claim takes a lease; saved queries are found and reused; publish merges
            under leases.
  baseline  no coverage in plan_work, no leases, no query memory; publish merges without leases.
Agents alternate turns (A, B, A, B...) in one process, which is how their work overlaps in time. Each action is one JSON object
{"tool": ..., "args": {...}} (constrained decoding on the local backend), so any chat model can drive it.

Backends: anthropic (ANTHROPIC_API_KEY set; SOVCTX_LIVE_MODEL, default claude-haiku-5-5), openai (SOVCTX_LLM_URL, loopback only),
local (llama-cpp-python with a GGUF at SOVCTX_GGUF). Every event goes to a JSONL replay log.
Run: python3 live/agents.py --db /tmp/fin.rl --seeds 3 --out live/runs/<name>
"""

from __future__ import annotations

import argparse
import json
import os
import random
import re
import shutil
import sys
import time
from pathlib import Path

H = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(H / "src"))
from sovharness.codemode import SOVCTX_SRC  # noqa: E402

sys.path.insert(0, str(SOVCTX_SRC))

from sovharness import envelope, grounding, providers, qmem  # noqa: E402

from sovctx import calls, coord  # noqa: E402
from sovctx import fork as fk  # noqa: E402
from sovctx import queries as q  # noqa: E402
from sovctx import reason as rs  # noqa: E402
from sovctx.db import open_store  # noqa: E402

UNITS_PER_AGENT = 3
MAX_TURNS = 16
RESULT_CHARS = 900
SCHEMA = """Graph (Relate, Cypher). Finance reliance subgraph:
(:Filing {id, form, fy, fp})-[:FILED_BY]->(:Company {id, name})
(:Event {id, item: '4.02', issue_date})-[:AMENDS]->(:Filing)      // 8-K non-reliance notice naming the filing's period
(:Fact {id, concept, val, period})-[:RESTS_ON {stale: true}]->(:Filing)   // XBRL facts that lost footing
(:Company)-[:HAS_SUBSIDIARY]->(:LegalEntity {name})               // Exhibit 21 subsidiaries
Pass values as parameters ($id), never pasted into the statement. Reads only."""

TOOLS = {
    "plan_work": ("List open root-cause filings, strongest first.", {"n": "int, default 8"}),
    "claim": ("Take a lease on a filing before working on it. Refused if another agent holds it.", {"id": "filing id"}),
    "find_query": ("Find saved queries by words before writing Cypher.", {"text": "what you need"}),
    "run_query": (
        "Run a saved query by id with params.",
        {"id": "query id", "params": 'object, e.g. {"id": "sec:accn/..."}'},
    ),
    "cypher": (
        "Run a read-only Cypher statement with params; returns up to 10 rows.",
        {"statement": "Cypher", "params": "object"},
    ),
    "save_query": (
        "Save a Cypher statement that worked so other agents can reuse it.",
        {"intent": "short_name", "description": "one line", "statement": "Cypher"},
    ),
    "record_finding": (
        "Record one finding on a filing: company, 8-K date, facts that lost footing (count), subsidiaries (count).",
        {"id": "filing id", "text": "one or two sentences"},
    ),
    "publish": ("Merge your findings (and saved queries) into the shared store.", {}),
    "finish": ("Stop when you have published findings on your filings.", {}),
}
COORD_ONLY = {"claim", "find_query", "run_query", "save_query"}
ALIGN_QUERY = (
    "MATCH (fl:Filing {id: $id}) OPTIONAL MATCH (fl)-[:FILED_BY]->(co:Company) OPTIONAL MATCH (e:Event)-[:AMENDS]->(fl) "
    "WITH fl, co, collect(DISTINCT e.issue_date) AS notice_dates OPTIONAL MATCH (x:Fact)-[:RESTS_ON {stale: true}]->(fl) "
    "WITH fl, co, notice_dates, count(DISTINCT x) AS facts_lost_footing OPTIONAL MATCH (co)-[:HAS_SUBSIDIARY]->(s:LegalEntity) "
    "RETURN fl.id AS filing, fl.form AS form, co.name AS company, notice_dates, facts_lost_footing, count(DISTINCT s) AS exhibit21_subsidiaries"
)


# ---------------------------------------------------------------- backends
class Backend:
    name = "none"

    def act(self, system, messages, tools, seed):  # -> (action dict, usage dict)
        raise NotImplementedError


def _action_schema(tools):
    return {
        "type": "object",
        "properties": {"tool": {"type": "string", "enum": sorted(tools)}, "args": {"type": "object"}},
        "required": ["tool", "args"],
    }


def _parse(text):
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        return {"tool": "invalid", "args": {"raw": (text or "")[:200]}}
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return {"tool": "invalid", "args": {"raw": m.group(0)[:200]}}


class Local(Backend):
    """llama-cpp-python in process, one Llama per agent so each keeps its own prompt cache."""

    name = "local"

    def __init__(self, path, n_ctx=8192, threads=None):
        from llama_cpp import Llama

        self.path, self.n_ctx, self.threads = path, n_ctx, threads or os.cpu_count()
        self.models, self.Llama = {}, Llama
        self.model_name = Path(path).name

    def _m(self, agent):
        if agent not in self.models:
            self.models[agent] = self.Llama(
                model_path=self.path, n_ctx=self.n_ctx, n_threads=self.threads, verbose=False, seed=0
            )
        return self.models[agent]

    def act(self, system, messages, tools, seed, agent="a"):
        m = self._m(agent)
        r = m.create_chat_completion(
            messages=[{"role": "system", "content": system}, *messages],
            response_format={"type": "json_object", "schema": _action_schema(tools)},
            temperature=0.7,
            seed=seed,
            max_tokens=320,
        )
        u = r.get("usage", {})
        return _parse(r["choices"][0]["message"]["content"]), {
            "in": u.get("prompt_tokens", 0),
            "out": u.get("completion_tokens", 0),
        }


class Remote(Backend):
    """Any provider from sovharness.providers (loopback servers, gateways, Anthropic). Remote ones need SOVCTX_ALLOW_REMOTE=1."""

    def __init__(self, provider):
        self.c = providers.Client(provider)
        self.name, self.model_name = provider.name, self.c.model_name

    def act(self, system, messages, tools, seed, agent="a"):
        return self.c.act(system, messages, _action_schema(tools), seed=seed)


def pick_backend():
    """SOVCTX_PROVIDER names one; otherwise local first (GGUF, then a loopback server that answers), remote only if opted in."""
    p = providers.choose()
    if p is None:
        return None
    if p.kind == "gguf":
        return Local(os.environ["SOVCTX_GGUF"])
    return Remote(p)


# ---------------------------------------------------------------- world
class World:
    def __init__(self, base_db, tmp, condition, log):
        self.coord = condition == "coord"
        self.grounded = condition.endswith("grounded")  # citation-or-abstain gate on record_finding
        if condition == "coord-grounded":
            self.coord = True
        self.base_db = base_db
        self.ledger = {}  # agent -> grounding.Ledger of every result rows it saw
        self.scores = []  # grounding of every finding attempt (gate on or off), for the metrics
        self.shared = Path(tmp) / "shared.rl"
        shutil.copy(base_db, self.shared)
        self.work = Path(tmp) / "work"
        self.work.mkdir(parents=True, exist_ok=True)
        self.forks, self.log = {}, log
        self.counts, self.seen = {}, {}
        if self.coord:  # query memory carried over from an earlier session (the scripted run saved it); baseline starts without memory
            with open_store(self.shared) as c:
                qmem.save_query(
                    c,
                    "earlier-session",
                    "finance_alignment",
                    "align a filing: company, 8-K 4.02 notice dates, XBRL facts that lost footing, Exhibit 21 subsidiaries",
                    ALIGN_QUERY,
                    {"id": ""},
                    None,
                    kind="cypher",
                )

    def bump(self, agent, k, n=1):
        self.counts.setdefault(agent, {}).setdefault(k, 0)
        self.counts[agent][k] += n

    def fork_of(self, agent):
        if agent not in self.forks:
            p = self.work / f"{agent}.rl"
            fk.fork(self.shared, p, agent)
            self.forks[agent] = p
        return self.forks[agent]

    def read_db(self, agent):
        return self.forks.get(agent, self.shared)

    # tools ---------------------------------------------------------
    def plan_work(self, agent, n=8):
        n = max(1, min(int(n or 8), 12))
        with open_store(self.shared) as c:
            groups = rs.triage(c, os.environ.get("SOVCTX_LIVE_DOMAIN", "finance"), n)["groups"]
            cov = {x["id"]: x for x in qmem.coverage(c, [g["root_cause"] for g in groups])} if self.coord else {}
        out = []
        for g in groups:
            row = {"id": g["root_cause"], "dependents": g["flags"]}
            if self.coord:
                cv = cov[g["root_cause"]]
                if cv["covered_by"]:
                    row["covered_by"] = cv["covered_by"]
                if cv["held_by"]:
                    row["held_by"] = cv["held_by"]
            out.append(row)
        res = {"filings": out}
        if self.coord:
            free = [r["id"] for r in out if not r.get("covered_by") and not r.get("held_by")]
            res["next_free"] = free[:3]
        return res

    def claim(self, agent, id):
        with open_store(self.shared) as c:
            r = coord.claim(c, agent, id, "review", "finance alignment", 60)
        if not r["granted"]:
            self.bump(agent, "lease_refused")
            return {
                "granted": False,
                "held_by": [x["agent"] for x in r["collisions"]],
                "advice": "pick another filing from plan_work",
            }
        self.bump(agent, "lease_granted")
        return {"granted": True, "lease": r["lease"]}

    def find_query(self, agent, text=""):
        hits = []
        for db in {str(self.shared), str(self.read_db(agent))}:
            with open_store(db) as c:
                hits += qmem.find_queries(c, None, text)["queries"]
        seen, out = set(), []
        for h in hits:
            if h["id"] not in seen:
                seen.add(h["id"])
                out.append({k: h[k] for k in ("id", "intent", "description", "params", "uses", "author")})
        if not out:  # small library: words that match nothing (e.g. an id) still list what exists
            for db in {str(self.shared), str(self.read_db(agent))}:
                with open_store(db) as c:
                    out += [
                        {k: h[k] for k in ("id", "intent", "description", "params", "uses", "author")}
                        for h in qmem.find_queries(c, None, "", 50)["queries"]
                        or [
                            {
                                "id": r["id"],
                                "intent": r["intent"],
                                "description": r["description"],
                                "params": r["params"],
                                "uses": r["uses"],
                                "author": r["author"],
                            }
                            for r in q.run(
                                c,
                                "MATCH (x:Query) RETURN x.id AS id, x.intent AS intent, x.description AS description, x.param_names AS params, x.uses AS uses, x.author AS author ORDER BY x.uses DESC",
                                limit=3,
                            )["rows"]
                        ]
                    ]
        out = list({h["id"]: h for h in out}.values())
        if out:
            self.bump(agent, "query_found")
        return {"queries": out[:3]}

    def run_query(self, agent, id, params=None):
        for db in (self.read_db(agent), self.shared):
            with open_store(db) as c:
                found = bool(q.run(c, "MATCH (x:Query {id: $i}) RETURN x.id AS id", {"i": id}, 1)["rows"])
            if found:  # the store allows one open at a time: close before run_saved opens it
                r = qmem.run_saved(db, id, params or {}, 10)
                self.bump(agent, "query_reused")
                self._saw(agent, r, id, params)
                return r
        return envelope.err("validation_error", "argument", f"no saved query {id}", "use find_query to get an id")

    def cypher(self, agent, statement, params=None):
        self.bump(agent, "cypher_written")
        self.bump(agent, "cypher_chars", len(statement or ""))
        with open_store(self.read_db(agent)) as c:
            try:
                r = q.cypher(c, statement, params=params or {}, limit=10)
                self._saw(agent, r, "cypher:" + (statement or ""), params)
                return r
            except Exception as e:  # engine errors go back to the model as error objects
                self.bump(agent, "cypher_error")
                return envelope.classify_exception(e)

    def save_query(self, agent, intent, description, statement):
        if str(statement).strip().startswith("query:"):
            return envelope.err(
                "validation_error",
                "argument",
                "that is a saved query id, not Cypher",
                "it is already saved: call run_query with it",
            )
        with open_store(self.fork_of(agent)) as c:
            try:
                q.cypher(c, statement, params={"id": "sec:accn/none"}, limit=1)
            except Exception as e:
                return envelope.classify_exception(e) | {
                    "hint": "save only a statement that ran; use $id as the parameter"
                }
            r = qmem.save_query(
                c, agent, intent or "finance_alignment", description or "", statement, {"id": ""}, None, kind="cypher"
            )
        self.bump(agent, "query_saved")
        return r

    def _saw(self, agent, r, query=None, params=None):
        self.ledger.setdefault(agent, grounding.Ledger()).add(query or "tool", r.get("rows"), query, params)
        if r.get("rows"):
            self.seen.setdefault(agent, set()).update(
                qmem._ids_in(r["rows"])
                + [v for row in r["rows"] for v in row.values() if isinstance(v, str) and v.startswith("sec:")]
            )

    def record_finding(self, agent, id, text):
        if id not in self.seen.get(agent, set()):
            self.bump(agent, "finding_without_data")
        with open_store(self.base_db) as c:  # ground against the untouched source store, never the agent's own writes
            g = grounding.ground(c, text or "", id, self.ledger.get(agent, grounding.Ledger()))
        self.scores.append(
            {
                "agent": agent,
                "id": id,
                "text": text,
                "score": g["score"],
                "verdict": g["verdict"],
                "counts": g["counts"],
                "numbers": [c["status"] for c in g["claims"] if c["kind"] in ("count", "date")],
            }
        )
        if self.grounded and g["verdict"] == "abstain":
            self.bump(agent, "finding_refused_ungrounded")
            return {
                "recorded": False,
                "grounding": grounding.badge(g),
                "why_not": g["reasons"][:4],
                "hint": "run the alignment query for this filing and restate only the values it returned",
            }
        with open_store(self.fork_of(agent)) as c:
            r = qmem.add_finding(c, agent, id, text)
            c.execute(
                "MATCH (f:Finding {id: $f}) SET f.grounding_score = $s, f.grounding_grade = $g, f.grounding_verdict = $v",
                {"f": r["finding"], "s": g["score"], "g": g["grade"], "v": g["verdict"]},
            )
        self.bump(agent, "findings")
        return {**r, "grounding": grounding.badge(g)}

    def publish(self, agent):
        if agent not in self.forks:
            return {"merged": 0, "note": "nothing recorded yet"}
        if self.coord:
            r = qmem.publish(self.forks[agent], self.shared, agent)
            self.bump(agent, "publish_refused", len(r["collisions"]))
            return {"merged": r["merged"], "refused": [x["id"] for x in r["collisions"]]}
        with open_store(self.forks[agent]) as c:
            recs = [x for x in fk.delta(c) if not (x["kind"] == "node" and x["label"] == "Lease")]
        with open_store(self.shared) as s:
            r = fk.merge(s, recs)
        return {"merged": r["added"]}


def truth(db, ids):
    out = {}
    with open_store(db) as c:
        for i in ids:
            r = q.run(
                c,
                "MATCH (fl:Filing {id: $i}) OPTIONAL MATCH (fl)-[:FILED_BY]->(co:Company) OPTIONAL MATCH (e:Event)-[:AMENDS]->(fl) "
                "WITH fl, co, collect(DISTINCT e.issue_date) AS ev OPTIONAL MATCH (x:Fact)-[:RESTS_ON {stale: true}]->(fl) "
                "WITH fl, co, ev, count(DISTINCT x) AS lost OPTIONAL MATCH (co)-[:HAS_SUBSIDIARY]->(s) "
                "RETURN co.name AS company, ev, lost, count(DISTINCT s) AS subs",
                {"i": i},
                1,
            )["rows"]
            out[i] = r[0] if r else None
    return out


def accurate(text, t):
    if not t or not t["company"]:
        return False
    first = re.sub(r"[^a-z0-9]", "", t["company"].lower().split()[0])
    nums = set(re.findall(r"\b\d+\b", text))
    return first in re.sub(r"[^a-z0-9 ]", "", text.lower()) and str(t["lost"]) in nums


# ---------------------------------------------------------------- loop
def system_prompt(agent, tools, grounded=False):
    lines = [f"- {n}: {d} args: {json.dumps(a)}" for n, (d, a) in TOOLS.items() if n in tools]
    if "claim" in tools:
        coordination = (
            "Other agents work on the same queue at the same time. plan_work marks covered_by/held_by and lists next_free: work only on "
            "next_free filings; claim before working; use the saved query instead of writing Cypher."
        )
        steps = (
            'Per filing: claim -> find_query -> run_query with params {"id": <filing id>} -> record_finding -> publish.'
        )
    else:
        coordination = "Work through the queue."
        steps = 'Per filing: cypher with params {"id": <filing id>} -> record_finding -> publish.'
    goal = (
        f"You are agent {agent}, aligning SEC finance records to find reported numbers that should not be relied on (a reliance and risk "
        f"signal, not investment advice). Goal: cover {UNITS_PER_AGENT} root-cause filings from plan_work. For each filing: get its company, "
        "the 8-K Item 4.02 notice date, how many XBRL facts lost footing, and how many Exhibit 21 subsidiaries the company lists; then "
        "record_finding with those four items, using only numbers a query returned. Publish after each finding. Then finish."
    )
    if grounded:
        goal += (
            " Every finding is checked against the graph: each number, date and company name must appear in a result you received "
            "for that filing, or the finding is refused. If you have no result, say nothing rather than guess."
        )
    return "\n".join(
        [
            goal,
            steps,
            coordination,
            "",
            SCHEMA,
            "",
            "Tools:",
            *lines,
            "",
            'Each reply is exactly one JSON object: {"tool": "<name>", "args": {...}}.',
        ]
    )


def compact(x):
    s = json.dumps(x, default=str, ensure_ascii=False)
    return s if len(s) <= RESULT_CHARS else s[: RESULT_CHARS - 20] + '..."(cut)"'


def run_episode(backend, base_db, condition, seed, tmp, log):
    w = World(base_db, tmp, condition, log)
    tools = set(TOOLS) - (set() if w.coord else COORD_ONLY)
    agents = ["agent-a", "agent-b"]
    hist = {a: [{"role": "user", "content": "Start. Your first step is plan_work."}] for a in agents}
    done, usage = set(), {a: {"in": 0, "out": 0, "turns": 0, "invalid": 0} for a in agents}
    last = {}
    rnd = random.Random(seed)
    order = agents[:] if rnd.random() < 0.5 else agents[::-1]
    t0 = time.time()
    for turn in range(MAX_TURNS):
        for a in order:
            if a in done:
                continue
            with calls.context(
                agent=a, run=f"{condition}-s{seed}", purpose=f"turn {turn}"
            ):  # every model call is traced to this agent
                act, u = backend.act(system_prompt(a, tools, w.grounded), hist[a], tools, seed * 100 + turn, agent=a)
            usage[a]["in"] += u["in"]
            usage[a]["out"] += u["out"]
            usage[a]["turns"] += 1
            tool, args = act.get("tool"), act.get("args") or {}
            if tool not in tools:
                usage[a]["invalid"] += 1
                res = {"error": f"unknown tool {tool!r}", "tools": sorted(tools)}
            elif tool == "finish":
                done.add(a)
                res = {"ok": True}
            else:
                try:
                    res = getattr(w, tool)(a, **{k: v for k, v in args.items() if k in TOOLS[tool][1]})
                except TypeError as e:
                    usage[a]["invalid"] += 1
                    res = {"error": f"bad arguments: {e}", "expected": TOOLS[tool][1]}
                except Exception as e:  # tool failures are shown to the model, like an MCP isError
                    res = envelope.classify_exception(e)
            key = json.dumps([tool, args], sort_keys=True, default=str)
            if last.get(a) == key and isinstance(res, dict):
                res = {**res, "hint": "you just did this; move to the next step for this filing"}
            last[a] = key
            log.write(
                json.dumps(
                    {
                        "t": round(time.time() - t0, 2),
                        "seed": seed,
                        "condition": condition,
                        "agent": a,
                        "turn": turn,
                        "tool": tool,
                        "args": args,
                        "result": compact(res),
                        "tokens": u,
                    },
                    default=str,
                    ensure_ascii=False,
                )
                + "\n"
            )
            log.flush()
            hist[a] += [
                {"role": "assistant", "content": json.dumps(act, ensure_ascii=False)},
                {"role": "user", "content": "RESULT " + compact(res)},
            ]
        if len(done) == len(agents):
            break
    # outcome from the shared store
    with open_store(w.shared) as c:
        f = q.run(
            c, "MATCH (f:Finding)-[:CONCERNS]->(t) RETURN f.agent AS agent, t.id AS id, f.text AS text", limit=500
        )["rows"]
    tr = truth(w.shared, sorted({x["id"] for x in f}))
    by = {}
    for x in f:
        by.setdefault(x["id"], set()).add(x["agent"])
    with open(Path(getattr(log, "name", Path(tmp) / "x")).parent / f"grounding-{condition}-{seed}.json", "w") as gf:
        json.dump(w.scores, gf, default=str)
    return {
        "seed": seed,
        "condition": condition,
        "wall_s": round(time.time() - t0, 1),
        "published_findings": len(f),
        "distinct_filings_covered": len(by),
        "duplicate_filings": sum(1 for v in by.values() if len(v) > 1),
        "accurate_findings": sum(1 for x in f if accurate(x["text"], tr.get(x["id"]))),
        "precision": round(sum(1 for x in f if accurate(x["text"], tr.get(x["id"]))) / len(f), 3) if f else 0.0,
        "finding_attempts": len(w.scores),
        "findings_refused_ungrounded": sum(w.counts.get(a, {}).get("finding_refused_ungrounded", 0) for a in agents),
        "invented_number_rate": _rate([s for x in w.scores for s in x["numbers"]], lambda s: s != "grounded"),
        "published_invented_numbers": _published_invented(w, f),
        "mean_grounding_score": round(sum(x["score"] for x in w.scores) / len(w.scores), 3) if w.scores else 0.0,
        "lease_refused": sum(w.counts.get(a, {}).get("lease_refused", 0) for a in agents),
        "publish_refused": sum(w.counts.get(a, {}).get("publish_refused", 0) for a in agents),
        "queries_saved": sum(w.counts.get(a, {}).get("query_saved", 0) for a in agents),
        "queries_reused": sum(w.counts.get(a, {}).get("query_reused", 0) for a in agents),
        "cypher_written": sum(w.counts.get(a, {}).get("cypher_written", 0) for a in agents),
        "findings_without_data": sum(w.counts.get(a, {}).get("finding_without_data", 0) for a in agents),
        "cypher_errors": sum(w.counts.get(a, {}).get("cypher_error", 0) for a in agents),
        "turns": sum(u["turns"] for u in usage.values()),
        "invalid_actions": sum(u["invalid"] for u in usage.values()),
        "tokens_in": sum(u["in"] for u in usage.values()),
        "tokens_out": sum(u["out"] for u in usage.values()),
        "per_agent": {a: {**usage[a], **w.counts.get(a, {})} for a in agents},
    }


def _rate(xs, bad):
    return round(sum(1 for x in xs if bad(x)) / len(xs), 3) if xs else 0.0


def _published_invented(w, published):
    """Numbers and dates in findings that reached the shared store but were not grounded when recorded."""
    texts = {x["text"] for x in published}
    return sum(1 for x in w.scores if x["text"] in texts for s in x["numbers"] if s != "grounded")


def stats(xs):
    if not xs:
        return None
    m = sum(xs) / len(xs)
    sd = (sum((x - m) ** 2 for x in xs) / (len(xs) - 1)) ** 0.5 if len(xs) > 1 else 0.0
    return {"mean": round(m, 2), "sd": round(sd, 2), "values": xs}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="/tmp/sovctx-finance.rl")
    ap.add_argument("--seeds", type=int, default=3)
    ap.add_argument("--out", default=str(H / "live" / "runs" / "latest"))
    ap.add_argument("--conditions", default="baseline,coord")
    a = ap.parse_args()
    be = pick_backend()
    if be is None:
        raise SystemExit(
            "no model: set SOVCTX_GGUF, run a loopback server (llama-server, Ollama, LM Studio, vLLM) or SOVCTX_PROVIDER=<name> (remote needs SOVCTX_ALLOW_REMOTE=1); `make demo-agents-live` replays the recorded log instead"
        )
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    runs = []
    with open(out / "replay.jsonl", "w") as log:
        log.write(
            json.dumps(
                {
                    "meta": {
                        "backend": be.name,
                        "model": be.model_name,
                        "units_per_agent": UNITS_PER_AGENT,
                        "max_turns": MAX_TURNS,
                    }
                }
            )
            + "\n"
        )
        for seed in range(1, a.seeds + 1):
            for cond in a.conditions.split(","):
                tmp = Path(os.environ.get("TMPDIR", "/tmp")) / f"live-{cond}-{seed}-{os.getpid()}"
                shutil.rmtree(tmp, ignore_errors=True)
                tmp.mkdir(parents=True)
                r = run_episode(be, a.db, cond, seed, tmp, log)
                runs.append(r)
                print(json.dumps({k: v for k, v in r.items() if k != "per_agent"}), flush=True)
                shutil.rmtree(tmp, ignore_errors=True)
    keys = [
        "published_findings",
        "distinct_filings_covered",
        "duplicate_filings",
        "accurate_findings",
        "precision",
        "finding_attempts",
        "findings_refused_ungrounded",
        "invented_number_rate",
        "published_invented_numbers",
        "mean_grounding_score",
        "lease_refused",
        "publish_refused",
        "queries_saved",
        "queries_reused",
        "cypher_written",
        "cypher_errors",
        "findings_without_data",
        "turns",
        "invalid_actions",
        "tokens_in",
        "tokens_out",
        "wall_s",
    ]
    summary = {
        c: {k: stats([r[k] for r in runs if r["condition"] == c]) for k in keys} for c in a.conditions.split(",")
    }
    (out / "results.json").write_text(
        json.dumps({"backend": be.name, "model": be.model_name, "summary": summary, "runs": runs}, indent=1)
    )
    md = [
        f"Model: {be.model_name} ({be.name}); {a.seeds} seeds; 2 agents x {UNITS_PER_AGENT} filings each; max {MAX_TURNS} turns per agent.",
        "",
        "| metric (mean ± sd over seeds) | " + " | ".join(a.conditions.split(",")) + " |",
        "|---|" + "---|" * len(a.conditions.split(",")),
    ]
    for k in keys:
        md.append(
            f"| {k} | "
            + " | ".join(f"{summary[c][k]['mean']} ± {summary[c][k]['sd']}" for c in a.conditions.split(","))
            + " |"
        )
    (out / "results.md").write_text("\n".join(md) + "\n")
    print("\n".join(md))


if __name__ == "__main__":
    main()
