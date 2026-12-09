"""Chat router: direction of 'rest on' and honest fallback for unmatched questions."""

from sovctx import agent
from sovctx.db import open_store
from sovctx.mcp_server import DEFAULT_DB


def _tool(conn, text):
    return agent.route(text, conn)[0]


def test_which_decisions_rest_on_a_statute_looks_down():
    with open_store(DEFAULT_DB) as conn:
        assert _tool(conn, "Which decisions rest on Tex. Tax Code 151.052 and are stale?") == "sovctx_dependents"
        assert _tool(conn, "which decisions rely on statute:Tex. Tax Code § 151.051") == "sovctx_dependents"


def test_what_does_a_decision_rest_on_looks_up():
    with open_store(DEFAULT_DB) as conn:
        assert _tool(conn, "what does opinion:cap:9488519 rest on") == "sovctx_rests_on"


def test_unmatched_question_is_labeled_as_text_search():
    with open_store(DEFAULT_DB) as conn:
        out = agent.answer_router(conn, "what is the capital of France")
    assert out["answer"].startswith(agent.NO_RULE)
