from conftest import build
from localguide.agent import grounding_gaps


def test_multi_illness_context_links_shared_measures(env):
    _, guide, sid, _ = env
    lines, ids = guide.build_context("How am I doing overall?", sid, "health")
    assert {"concern:t2d", "concern:ckd", "concern:htn"} <= set(ids)
    links = [l for l in lines if l.startswith("[link:egfr]")]
    assert links and "Type 2 diabetes" in links[0] and "Chronic kidney disease" in links[0]


def test_concern_question_pulls_all_its_measures(env):
    _, guide, sid, _ = env
    _, ids = guide.build_context("How are my kidney numbers?", sid, "health")
    for m in ("egfr", "creatinine"):
        assert f"trend:{m}" in ids
    assert any(i.startswith("obs:") for i in ids)


def test_trend_arithmetic_done_in_code(env):
    _, guide, sid, _ = env
    lines, _ = guide.build_context("What is my a1c trend?", sid, "health")
    t = next(l for l in lines if l.startswith("[trend:hba1c]"))
    assert "from 8.1 to 7.2" in t and "change -0.9" in t


def test_range_flag_uses_report_range(env):
    _, guide, sid, _ = env
    lines, _ = guide.build_context("potassium", sid, "health")
    assert any("Potassium = 5.1" in l and "above range" in l for l in lines)


def test_routing_across_domains(env):
    _, guide, *_ = env
    assert guide.route("Is my A1c getting better?") == "health"
    assert guide.route("When does my landlord have to return the deposit?") == "legal"
    assert guide.route("Should I pay down the credit card debt first?") == "finance"
    assert guide.route("Compare these two job offers") == "career"
    assert guide.route("hello") is None


def test_model_per_domain(env, monkeypatch):
    _, guide, *_ = env
    assert guide.model_for("health").startswith("medgemma")
    monkeypatch.setenv("LOCALGUIDE_MODEL_HEALTH", "my-finetune")
    assert guide.model_for("health") == "my-finetune"


def test_red_flag_escalates_without_calling_model():
    class Boom:
        def generate(self, *a):
            raise AssertionError("model must not be called")

    _, guide, *_ = build(generator=Boom())
    a = guide.ask("I have chest pain and my left arm hurts", "pat")
    assert a.outcome == "escalated" and "911" in a.text


def test_red_flags_checked_across_all_domains():
    class Boom:
        def generate(self, *a):
            raise AssertionError

    _, guide, *_ = build(generator=Boom())
    assert guide.ask("They want me to pay the IRS in gift cards", "pat", domain="health").outcome == "escalated"


def test_grounding_rejects_invented_number():
    class Liar:
        def generate(self, *a):
            return "Your A1c is 6.4 % [obs:1], which is great."

    store, guide, *_ = build(generator=Liar())
    a = guide.ask("What is my latest a1c?", "pat")
    assert a.outcome == "ungrounded" and a.unsupported_numbers == ["6.4"]
    assert "7.2" in a.text  # evidence shown instead
    row = store.one("MATCH (a:Answer) RETURN a.outcome AS o ORDER BY a.id DESC LIMIT 1")
    assert row["o"] == "ungrounded"


def test_grounding_accepts_cited_numbers():
    assert grounding_gaps("A1c fell to 7.2 % [obs:9] (change -0.9)", "[obs:9] A1c = 7.2 % ... change -0.9") == []


def test_subject_isolation(env):
    store, guide, _, _ = env
    other = store.subject("someone-else")
    lines, _ = guide.build_context("kidney potassium ibuprofen", other, "health")
    assert not any(l.startswith(("[obs:", "[chunk:")) for l in lines)


def test_end_to_end_answer_is_cited_and_audited(env):
    store, guide, *_ = env
    a = guide.ask("How are my kidney numbers trending?", "pat")
    assert a.outcome == "answered" and a.domain == "health"
    assert "[trend:egfr]" in a.text or "[obs:" in a.text
    assert store.one("MATCH (a:Answer) RETURN count(a) AS n")["n"] == 1
    cited = store.one("MATCH (:Subject {name:'pat'})-[:ASKED]->(:Answer)-[:CITED]->(x) RETURN count(x) AS n")["n"]
    assert cited >= 2  # the audit node links to the exact records it used
