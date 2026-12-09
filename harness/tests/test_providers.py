import json

import pytest
from sovharness import providers as P

ENV = (
    "SOVCTX_PROVIDER",
    "SOVCTX_ALLOW_REMOTE",
    "SOVCTX_GGUF",
    "SOVCTX_LLM_URL",
    "ANTHROPIC_API_KEY",
    "OPENROUTER_API_KEY",
    "AI_GATEWAY_API_KEY",
)
SCHEMA = {
    "type": "object",
    "properties": {"tool": {"type": "string"}, "args": {"type": "object"}},
    "required": ["tool", "args"],
}


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    for k in ENV:
        monkeypatch.delenv(k, raising=False)


def no_probe(_):
    return False


def test_nothing_configured_returns_none():
    assert P.choose(probe=no_probe) is None


def test_remote_key_alone_is_not_used(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    monkeypatch.setenv("OPENROUTER_API_KEY", "k")
    assert P.choose(probe=no_probe) is None  # never silently leaves the machine


def test_local_beats_remote_even_when_remote_allowed(monkeypatch):
    monkeypatch.setenv("SOVCTX_ALLOW_REMOTE", "1")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    assert P.choose(probe=lambda u: "11434" in u).name == "ollama"
    assert P.choose(probe=no_probe).name == "anthropic"


def test_explicit_remote_refused_without_opt_in(monkeypatch):
    with pytest.raises(P.RemoteRefused):
        P.choose("openrouter")
    monkeypatch.setenv("SOVCTX_ALLOW_REMOTE", "1")
    assert P.choose("openrouter").name == "openrouter"


def test_loopback_url_is_local_and_remote_url_is_not(monkeypatch):
    monkeypatch.setenv("SOVCTX_LLM_URL", "http://127.0.0.1:8080/v1")
    assert P.choose(probe=no_probe).name == "openai-compat" and P.registry()["openai-compat"].local
    monkeypatch.setenv("SOVCTX_LLM_URL", "https://example.com/v1")
    assert not P.registry()["openai-compat"].local
    with pytest.raises(P.RemoteRefused):
        P.choose(probe=no_probe)  # configured but remote and not allowed -> refuse loudly


def test_openrouter_body_denies_data_collection_and_forces_schema():
    b = P.request_body(P.registry()["openrouter"], "m", "sys", [{"role": "user", "content": "x"}], SCHEMA, seed=1)
    assert b["provider"] == {"data_collection": "deny", "zdr": True, "require_parameters": True}
    assert b["response_format"]["type"] == "json_schema" and b["response_format"]["json_schema"]["strict"] is True
    assert b["messages"][0] == {"role": "system", "content": "sys"} and b["seed"] == 1


def test_vercel_body_asks_zero_retention():
    b = P.request_body(P.registry()["vercel"], "m", "s", [], SCHEMA)
    assert b["providerOptions"]["gateway"]["zeroDataRetention"] is True


def test_anthropic_body_uses_output_config(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "secret")
    p = P.registry()["anthropic"]
    b = P.request_body(p, "claude-haiku-5-5", "s", [], SCHEMA)
    assert b["output_config"]["format"] == {"type": "json_schema", "schema": SCHEMA} and b["system"] == "s"
    assert P.headers(p)["x-api-key"] == "secret" and P.endpoint(p).endswith("/v1/messages")


def test_describe_never_leaks_keys(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-secret")
    text = json.dumps(P.describe())
    assert "sk-or-secret" not in text and '"key_set": true' in text


def test_read_response_both_shapes():
    a, u = P.read_response(
        P.registry()["ollama"],
        {
            "choices": [{"message": {"content": '{"tool":"finish","args":{}}'}}],
            "usage": {"prompt_tokens": 5, "completion_tokens": 2},
        },
    )
    assert a["tool"] == "finish" and u == {"in": 5, "out": 2}
    a, u = P.read_response(
        P.registry()["anthropic"],
        {
            "content": [{"type": "text", "text": '{"tool":"claim","args":{"id":"x"}}'}],
            "usage": {"input_tokens": 3, "output_tokens": 1},
        },
    )
    assert a == {"tool": "claim", "args": {"id": "x"}} and u == {"in": 3, "out": 1}
