"""Agent tools over the Relate graph, and a tool-calling loop for local models.

Every call is recorded as a ToolCall node (relatedb.ai tool-call provenance recipe) with TOUCHED
edges to the records it returned. The final answer must only contain numbers that appear in the
tool outputs or the question, or it is withheld.
"""

from __future__ import annotations

import json
import re

from .agent import NUMBER, Answer
from .causal import CausalGraph, estimate_effect
from .db import GraphStore, QueryRejected
from .decision import InvalidSpec, analyze, monitor_plan
from .kb import GovernanceError, KnowledgeBase
from .reasoning import RuleBaseError, decide
from .trace import add, event, span

TOOL_SPECS = [
    {
        "name": "get_schema",
        "description": "List node labels with properties, relationship types and indexes.",
        "parameters": {"type": "object", "properties": {}},
    },
    {
        "name": "read_cypher",
        "description": "Run a read-only, bounded Cypher query (needs LIMIT or an aggregate). "
        "Pass values in params, never inline. The subject's name is available as $me.",
        "parameters": {
            "type": "object",
            "required": ["cypher"],
            "properties": {"cypher": {"type": "string"}, "params": {"type": "object"}},
        },
    },
    {
        "name": "get_trend",
        "description": "Recent results for one measure with reference ranges and computed change.",
        "parameters": {"type": "object", "required": ["measure"], "properties": {"measure": {"type": "string"}}},
    },
    {
        "name": "causal_paths",
        "description": "Directed causal paths between two factors with net direction.",
        "parameters": {
            "type": "object",
            "required": ["source", "target"],
            "properties": {"source": {"type": "string"}, "target": {"type": "string"}},
        },
    },
    {
        "name": "identify_effect",
        "description": "Confounders, mediators and valid adjustment sets for treatment -> outcome.",
        "parameters": {
            "type": "object",
            "required": ["treatment", "outcome"],
            "properties": {"treatment": {"type": "string"}, "outcome": {"type": "string"}},
        },
    },
    {
        "name": "what_moves",
        "description": "Factors downstream of a factor and the direction each may move.",
        "parameters": {"type": "object", "required": ["factor"], "properties": {"factor": {"type": "string"}}},
    },
    {
        "name": "estimate_effect",
        "description": "Before/after change in a measure around a dated event, with confounding events.",
        "parameters": {
            "type": "object",
            "required": ["event_id", "measure"],
            "properties": {"event_id": {"type": "integer"}, "measure": {"type": "string"}},
        },
    },
    {
        "name": "analyze_decision",
        "description": "Expected value, value of information, regret and sensitivity for "
        "options and scenarios the person supplied (probabilities need a source).",
        "parameters": {"type": "object", "required": ["spec"], "properties": {"spec": {"type": "object"}}},
    },
    {
        "name": "kb_ask",
        "description": "Answer a clinical question only from approved knowledge-base content, cited by id and version.",
        "parameters": {"type": "object", "required": ["question"], "properties": {"question": {"type": "string"}}},
    },
    {
        "name": "run_care_model",
        "description": "Run an approved care process model against the person's records; returns the path and what data is missing.",
        "parameters": {"type": "object", "required": ["cpm"], "properties": {"cpm": {"type": "string"}}},
    },
    {
        "name": "reason",
        "description": "Deterministic layered reasoning over the person's records with checked proofs; "
        "optionally include approved care models by id.",
        "parameters": {"type": "object", "properties": {"cpms": {"type": "array", "items": {"type": "string"}}}},
    },
]


class Toolbox:
    def __init__(self, store: GraphStore, subject: str, domain: str | None = None, kb: KnowledgeBase | None = None):
        self.store, self.subject, self.domain, self.kb = store, subject, domain, kb
        self._graph: CausalGraph | None = None

    @property
    def graph(self) -> CausalGraph:
        if self._graph is None:
            self._graph = CausalGraph.from_store(self.store)
        return self._graph

    def call(self, name: str, args: dict) -> tuple[dict, dict[str, list]]:
        """Returns (result, touched ids)."""
        fn = getattr(self, f"t_{name}", None)
        if fn is None:
            raise KeyError(f"unknown tool {name!r}")
        return fn(**args)

    # ---- tools ------------------------------------------------------------------------
    def t_get_schema(self):
        return self.store.schema(), {}

    def t_read_cypher(self, cypher: str, params: dict | None = None):
        params = dict(params or {})
        params.setdefault("me", self.subject)
        # Scope guard: an agent session may read only its own subject's personal records.
        if re.search(r":\s*Subject\b", cypher) and "$me" not in cypher:
            raise QueryRejected("queries that match Subject nodes must bind the subject as $me")
        return self.store.read_query(cypher, params), {}

    def t_get_trend(self, measure: str):
        rows = self.store.recent_observations(self.subject, measure, 10)
        res = {"measure": measure, "results": rows}
        if len(rows) >= 2:
            res["change"] = round(rows[0]["value"] - rows[-1]["value"], 6)
            res["from"], res["to"] = rows[-1]["observed_at"], rows[0]["observed_at"]
        return res, {"obs": [r["id"] for r in rows], "factor": [measure]}

    def t_causal_paths(self, source: str, target: str):
        paths = self.store.causal_paths(source, target)
        return {"paths": paths, "net": _net(p["sign"] for p in paths)}, {"factor": [source, target]}

    def t_identify_effect(self, treatment: str, outcome: str):
        return self.graph.identify(treatment, outcome), {"factor": [treatment, outcome]}

    def t_what_moves(self, factor: str):
        rows = self.store.downstream(factor)
        return {"factor": factor, "downstream": [{**r, "net": _net(r["signs"])} for r in rows]}, {
            "factor": [factor] + [r["id"] for r in rows]
        }

    def t_estimate_effect(self, event_id: int, measure: str):
        r = estimate_effect(self.store, self.subject, int(event_id), measure, self.graph)
        return r, {"obs": r["observation_ids"], "factor": [measure]}

    def t_kb_ask(self, question: str):
        if self.kb is None:
            raise KeyError("no knowledge base attached")
        return self.kb.ask(question), {}

    def t_run_care_model(self, cpm: str):
        if self.kb is None:
            raise KeyError("no knowledge base attached")
        r = self.kb.run_cpm(cpm, self.subject)
        return r, {"obs": r["observations_used"]}

    def t_reason(self, cpms: list | None = None):
        r = decide(self.store, self.subject, self.kb, cpms=list(cpms or []), domain=self.domain or "health")
        return r, {}

    def t_analyze_decision(self, spec: dict):
        res = analyze(spec)
        res["monitor"] = monitor_plan(self.store, spec)
        res["decision_id"] = self.store.save_decision(self.subject, spec, res)
        return res, {"factor": [o["factor"] for o in spec["options"] if o.get("factor")]}


def _net(signs) -> str:
    s = set(signs)
    return "none" if not s else "raises" if s == {1} else "lowers" if s == {-1} else "mixed"


class ToolAgent:
    """Loop: model proposes tool calls -> run them -> feed results back -> final answer -> verify."""

    SYSTEM = (
        "You answer questions about the person's own records using tools. Call tools to get facts; "
        "never state a number that no tool returned. Causal results are assumptions to discuss with a "
        "professional, not advice. Finish with a short answer that names the tools' findings."
    )

    def __init__(
        self, store: GraphStore, model_client, model: str, max_steps: int = 6, kb: KnowledgeBase | None = None
    ):
        self.store, self.client, self.model, self.max_steps, self.kb = store, model_client, model, max_steps, kb

    def ask(self, question: str, subject: str, domain: str | None = None) -> Answer:
        with span("agent.session", question, model=self.model, subject=subject) as sp:
            a = self._ask(question, subject, domain)
            if isinstance(sp, dict):
                add(sp, "produces", [f"answer:{sp['id']}"])
            sp["attrs"] = {"model": self.model, "outcome": a.outcome, "unsupported": a.unsupported_numbers}
            return a

    def _ask(self, question: str, subject: str, domain: str | None = None) -> Answer:
        self.store.subject(subject)
        box = Toolbox(self.store, subject, domain, self.kb)
        session = self.store.start_session(subject)
        messages = [{"role": "system", "content": self.SYSTEM}, {"role": "user", "content": question}]
        evidence, cited, seq = [question], [], 0
        for turn in range(1, self.max_steps + 1):
            with span("agent.turn", f"turn {turn}"):
                msg = self.client.chat(self.model, messages, TOOL_SPECS)
                calls = msg.get("tool_calls") or []
                messages.append(msg)
                event(
                    "model.reply",
                    ("calls " + ", ".join(c["function"]["name"] for c in calls)) if calls else "final answer draft",
                    model=self.model,
                    text=msg.get("content", "")[:600],
                )
                if not calls:
                    text = msg.get("content", "")
                    gaps = [n for n in NUMBER.findall(text) if float(n) not in _numbers(" ".join(evidence))]
                    outcome = "ungrounded" if gaps else "answered"
                    event(
                        "grounding",
                        "every number traced to a tool result"
                        if not gaps
                        else f"withheld: {', '.join(gaps)} not in any tool result",
                        status="ok" if not gaps else "withheld",
                        uses=list(dict.fromkeys(cited)),
                        unsupported=gaps,
                        numbers=NUMBER.findall(text),
                    )
                    if gaps:
                        text = (
                            "I couldn't verify every number in the drafted answer. Tool results:\n"
                            + "\n".join(evidence[1:])[:2000]
                        )
                    self.store.audit(subject, domain, self.model, question, cited, text, outcome, session=session)
                    return Answer(text, outcome, domain, self.model, cited, gaps)
                for c in calls:
                    seq += 1
                    fn = c["function"]
                    args = fn.get("arguments") or {}
                    if isinstance(args, str):
                        args = json.loads(args or "{}")
                    with span("tool." + fn["name"], f"#{seq} {fn['name']}", args=args) as tsp:
                        try:
                            result, touched = box.call(fn["name"], args)
                            status, err = ("read", None)
                            if fn["name"] == "analyze_decision":
                                status = "committed"
                        except (
                            QueryRejected,
                            InvalidSpec,
                            GovernanceError,
                            RuleBaseError,
                            KeyError,
                            ValueError,
                            TypeError,
                        ) as e:
                            result, touched, status, err = {"error": str(e)}, {}, "rejected", str(e)
                        add(tsp, "uses", [f"{k}:{v}" for k, vs in touched.items() for v in vs])
                        if isinstance(tsp, dict):
                            tsp["status"] = "ok" if status != "rejected" else "refused"
                            tsp["error"] = err
                            tsp["attrs"]["result"] = _brief(result)
                    payload = json.dumps(result, default=str)
                    evidence.append(payload)
                    cited += [f"obs:{i}" for i in touched.get("obs", [])]
                    rows = len(result.get("rows", [])) if isinstance(result, dict) else 0
                    self.store.record_call(session, seq, fn["name"], question, status, rows, err, touched)
                    messages.append({"role": "tool", "content": payload[:8000], "tool_name": fn["name"]})
        text = "I stopped after the step limit without a final answer."
        self.store.audit(subject, domain, self.model, question, cited, text, "ungrounded", session=session)
        return Answer(text, "ungrounded", domain, self.model, cited)


def _brief(result) -> str:
    t = json.dumps(result, default=str)
    return t if len(t) <= 900 else t[:900] + " …"


def _numbers(text: str) -> set[float]:
    return {float(n) for n in NUMBER.findall(text)}
