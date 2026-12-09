import pytest
from conftest import build
from localguide.db import QueryRejected
from localguide.tools import ToolAgent, Toolbox


@pytest.fixture
def box():
    store, *_ = build()
    return store, Toolbox(store, "pat", "health")


def test_schema_discovery(box):
    _, b = box
    s, _ = b.call("get_schema", {})
    assert "Observation" in s["labels"] and "CAUSES" in s["relationships"]
    assert {i["name"] for i in s["indexes"]} >= {"chunk_embedding", "chunk_text"}


@pytest.mark.parametrize(
    "q",
    [
        "CREATE (:X) RETURN 1 LIMIT 1",
        "MATCH (o:Observation) DETACH DELETE o",
        "MATCH (o:Observation) RETURN o.value",  # unbounded
        "MATCH (s:Subject {name:'someone-else'})-[:HAS_OBS]->(o) RETURN o LIMIT 5",  # not scoped to $me
    ],
)
def test_read_cypher_guard(box, q):
    store, b = box
    before = store.one("MATCH (o:Observation) RETURN count(o) AS n")["n"]
    with pytest.raises(QueryRejected):
        b.call("read_cypher", {"cypher": q})
    assert store.one("MATCH (o:Observation) RETURN count(o) AS n")["n"] == before


def test_read_cypher_allows_bounded_parameterized(box):
    _, b = box
    r, _ = b.call(
        "read_cypher",
        {
            "cypher": "MATCH (:Subject {name:$me})-[:HAS_OBS]->(o:Observation)-[:OF]->(:Measure {id:$m}) "
            "RETURN o.value AS v ORDER BY o.observed_at DESC LIMIT 1",
            "params": {"m": "egfr"},
        },
    )
    assert r["rows"] == [{"v": 52.0}] and not r["truncated"]


class Scripted:
    def __init__(self, turns):
        self.turns, self.seen = list(turns), []

    def chat(self, model, messages, tools):
        self.seen.append(messages[-1])
        return self.turns.pop(0)


def call(name, **args):
    return {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": name, "arguments": args}}]}


def test_agent_loop_grounded_with_provenance():
    store, *_ = build()
    client = Scripted(
        [
            call("get_trend", measure="hba1c"),
            {"role": "assistant", "content": "A1c went from 8.1 to 7.2 (change -0.9)."},
        ]
    )
    a = ToolAgent(store, client, "medgemma2-e4b").ask("Is my A1c improving?", "pat", "health")
    assert a.outcome == "answered" and "obs:" in " ".join(a.context_ids)
    calls = store.q(
        "MATCH (:Session)-[h:HAS_CALL]->(c:ToolCall)-[:TOUCHED]->(o:Observation) "
        "RETURN c.name AS name, c.status AS status, count(o) AS n, h.ts AS ts LIMIT 5"
    )
    assert calls[0]["name"] == "get_trend" and calls[0]["status"] == "read" and calls[0]["n"] == 2
    assert isinstance(calls[0]["ts"], int)
    assert store.one("MATCH (a:Answer)-[:IN_SESSION]->(:Session) RETURN count(a) AS n")["n"] == 1


def test_agent_withholds_invented_number():
    store, *_ = build()
    client = Scripted([call("get_trend", measure="hba1c"), {"role": "assistant", "content": "Your A1c is now 6.1."}])
    a = ToolAgent(store, client, "m").ask("A1c?", "pat", "health")
    assert a.outcome == "ungrounded" and a.unsupported_numbers == ["6.1"]


def test_agent_rejected_tool_call_is_recorded():
    store, *_ = build()
    client = Scripted(
        [
            call("read_cypher", cypher="MATCH (n) DETACH DELETE n"),
            {"role": "assistant", "content": "I can't change records."},
        ]
    )
    ToolAgent(store, client, "m").ask("Delete everything", "pat", "health")
    r = store.one("MATCH (c:ToolCall) RETURN c.status AS s, c.error AS e LIMIT 1")
    assert r["s"] == "rejected" and "read queries" in r["e"]
    assert store.one("MATCH (o:Observation) RETURN count(o) AS n")["n"] > 0
    assert "error" in client.seen[-1]["content"]  # the model saw the rejection


def test_agent_causal_and_decision_tools():
    store, *_ = build()
    spec = {
        "question": "Ask about an ACE inhibitor or an SGLT2 inhibitor first?",
        "domain": "health",
        "scenarios": [
            {"name": "kidney_priority", "p": 0.7, "source": "my clinician"},
            {"name": "sugar_priority", "p": 0.3, "source": "my clinician"},
        ],
        "options": [
            {"name": "ace", "factor": "ace_arb", "payoffs": {"kidney_priority": 8, "sugar_priority": 4}},
            {"name": "sglt2", "factor": "sglt2i", "payoffs": {"kidney_priority": 7, "sugar_priority": 8}},
        ],
    }
    client = Scripted(
        [
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {"function": {"name": "identify_effect", "arguments": {"treatment": "sbp", "outcome": "egfr"}}},
                    {"function": {"name": "analyze_decision", "arguments": {"spec": spec}}},
                ],
            },
            {
                "role": "assistant",
                "content": "Adjust for age and hba1c. The sglt2 option has the higher expected value.",
            },
        ]
    )
    a = ToolAgent(store, client, "m").ask("Help me prepare for my appointment", "pat", "health")
    assert a.outcome == "answered"
    d = store.one(
        "MATCH (:Subject {name:'pat'})-[:FACES]->(d:Decision)-[:HAS_OPTION]->(o:Option)-[:ACTS_ON]->(f:Factor) "
        "RETURN d.best AS best, count(o) AS n LIMIT 1"
    )
    assert d == {"best": "sglt2", "n": 2}


def test_agent_kb_and_reasoning_tools():
    from pathlib import Path

    from localguide.kb import KnowledgeBase

    store, guide, *_ = build()
    kb = KnowledgeBase(store, guide.embedder)
    kb.load(Path(__file__).parents[1] / "content" / "demo_kb.yaml", author="dr_a")
    for kind, cid in [("topic", "ckd_diabetes"), ("faq", "staging"), ("cpm", "ckd_stage")]:
        kb.transition(kind, cid, "in_review", by="dr_a")
        kb.transition(kind, cid, "approved", by="dr_b")
    client = Scripted(
        [
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {
                        "function": {
                            "name": "kb_ask",
                            "arguments": {"question": "How is chronic kidney disease staged?"},
                        }
                    },
                    {"function": {"name": "run_care_model", "arguments": {"cpm": "ckd_stage"}}},
                    {"function": {"name": "reason", "arguments": {"cpms": ["ckd_stage"]}}},
                ],
            },
            {
                "role": "assistant",
                "content": "Your records place you at G3a A2; discuss potassium, shared by two conditions.",
            },
        ]
    )
    a = ToolAgent(store, client, "m", kb=kb).ask("Where do my kidney results put me?", "pat", "health")
    assert a.outcome == "answered"
    names = [r["n"] for r in store.q("MATCH (c:ToolCall) RETURN c.name AS n ORDER BY c.seq LIMIT 10")]
    assert names == ["kb_ask", "run_care_model", "reason"]
