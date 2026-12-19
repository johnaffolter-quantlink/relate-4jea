"""Model providers for the harness: local first, remote only on explicit opt-in.

One registry maps a provider name to how to reach it, how to force a JSON action (structured output), and what leaves
the machine. Agents only ever need `act(system, messages, schema) -> (dict, usage)`, so the same harness, MCP tools
and skills run on an in-process GGUF, a loopback server (llama-server, Ollama, LM Studio, vLLM), a gateway
(LiteLLM, OpenRouter, Vercel AI Gateway) or Anthropic directly.

Privacy rules (enforced here, not by convention):
  * remote providers raise unless SOVCTX_ALLOW_REMOTE=1;
  * OpenRouter requests carry provider.data_collection="deny", provider.zdr=true and require_parameters=true, so the
    router may only pick endpoints that neither keep nor train on prompts and that honour the JSON schema;
  * Vercel AI Gateway requests ask for zero data retention per request;
  * keys come from the environment only and never appear in logs or `describe()`.
Docs checked 2026-12-09: llama.cpp tools/server/README.md (default 127.0.0.1:9931, --json-schema), docs.ollama.com
openai-compatibility + structured-outputs (localhost:11434/v1, response_format), lmstudio.ai structured-output
(localhost:1234/v1, json_schema), openrouter.ai structured-outputs + provider-selection (data_collection, zdr,
require_parameters), vercel.com/docs/ai-gateway zdr (ai-gateway.vercel.sh/v1), platform.claude.com structured-outputs
(output_config.format json_schema).
"""

from __future__ import annotations

import json
import os
import re
import urllib.request
from dataclasses import dataclass, field
from urllib.parse import urlparse

from sovctx import calls

LOOPBACK = {"127.0.0.1", "localhost", "::1"}


@dataclass(frozen=True)
class Provider:
    name: str
    kind: str  # gguf | openai | anthropic
    base_url: str = ""  # OpenAI-style base ending in /v1 (or the Anthropic API root)
    key_env: str = ""  # env var holding the key; empty = no key
    model_env: str = "SOVCTX_LLM_MODEL"
    default_model: str = ""
    schema_mode: str = "json_schema"  # json_schema | json_object | grammar (in-process)
    extra_body: dict = field(default_factory=dict)
    note: str = ""

    @property
    def local(self) -> bool:
        return self.kind == "gguf" or (urlparse(self.base_url).hostname or "") in LOOPBACK

    @property
    def egress(self) -> str:
        if self.local:
            return "none (stays on this machine)"
        if self.name == "openrouter":
            return "prompt to OpenRouter, then only providers with data_collection=deny and ZDR"
        if self.name == "vercel":
            return "prompt to Vercel AI Gateway with per-request zero data retention"
        return f"prompt to {urlparse(self.base_url).hostname}"


def _env_url(var, default):
    return os.environ.get(var, default).rstrip("/")


def registry() -> dict[str, Provider]:
    """Built fresh each call so env overrides (ports, gateway URLs) take effect in tests and long-lived servers."""
    return {
        # ---- local, no egress -------------------------------------------------------------------------------------
        "gguf": Provider(
            "gguf",
            "gguf",
            default_model=os.environ.get("SOVCTX_GGUF", ""),
            schema_mode="grammar",
            note="llama-cpp-python in process; schema compiled to a grammar",
        ),
        "llama-server": Provider(
            "llama-server",
            "openai",
            _env_url("SOVCTX_LLAMA_URL", "http://127.0.0.1:9931/v1"),
            default_model="local",
            note="llama.cpp server; check --port for your build",
        ),
        "ollama": Provider(
            "ollama",
            "openai",
            _env_url("SOVCTX_OLLAMA_URL", "http://127.0.0.1:11434/v1"),
            default_model="qwen2.5:3b",
            note="keep OLLAMA_HOST on loopback",
        ),
        "lmstudio": Provider(
            "lmstudio",
            "openai",
            _env_url("SOVCTX_LMSTUDIO_URL", "http://127.0.0.1:1234/v1"),
            default_model="local",
            note="schema output unreliable under ~7B per LM Studio docs",
        ),
        "vllm": Provider(
            "vllm", "openai", _env_url("SOVCTX_VLLM_URL", "http://127.0.0.1:8000/v1"), default_model="local"
        ),
        "openai-compat": Provider(
            "openai-compat",
            "openai",
            _env_url("SOVCTX_LLM_URL", "http://127.0.0.1:8080/v1"),
            key_env="SOVCTX_LLM_KEY",
            default_model="qwen2.5:3b",
            note="any OpenAI-style server or a self-hosted LiteLLM proxy",
        ),
        # ---- remote, opt-in -----------------------------------------------------------------------------------------
        "openrouter": Provider(
            "openrouter",
            "openai",
            "https://openrouter.ai/api/v1",
            key_env="OPENROUTER_API_KEY",
            default_model="qwen/qwen-2.5-7b-instruct",
            extra_body={"provider": {"data_collection": "deny", "zdr": True, "require_parameters": True}},
            note=":free models have tight rate limits and narrower provider choice",
        ),
        "vercel": Provider(
            "vercel",
            "openai",
            "https://ai-gateway.vercel.sh/v1",
            key_env="AI_GATEWAY_API_KEY",
            default_model="anthropic/claude-haiku-5-5",
            extra_body={"providerOptions": {"gateway": {"zeroDataRetention": True}}},
            note="ZDR needs a paid plan or credits",
        ),
        "anthropic": Provider(
            "anthropic",
            "anthropic",
            _env_url("ANTHROPIC_BASE_URL", "https://api.anthropic.com"),
            key_env="ANTHROPIC_API_KEY",
            model_env="SOVCTX_LIVE_MODEL",
            default_model="claude-haiku-5-5",
        ),
    }


AUTO_ORDER = (
    "gguf",
    "llama-server",
    "ollama",
    "lmstudio",
    "vllm",
    "openai-compat",
    "anthropic",
    "openrouter",
    "vercel",
)


class RemoteRefused(RuntimeError):
    pass


def _reachable(base_url, timeout=0.4) -> bool:
    try:
        with urllib.request.urlopen(base_url + "/models", timeout=timeout):
            return True
    except Exception:
        return False


def configured(p: Provider) -> bool:
    if p.kind == "gguf":
        return bool(os.environ.get("SOVCTX_GGUF"))
    if p.key_env and not p.local:
        return bool(os.environ.get(p.key_env))
    if p.name == "openai-compat":
        return bool(os.environ.get("SOVCTX_LLM_URL"))
    return False  # loopback servers are found by probing, see choose()


def check_allowed(p: Provider):
    if not p.local and os.environ.get("SOVCTX_ALLOW_REMOTE") != "1":
        raise RemoteRefused(
            f"{p.name} sends prompts off this machine ({p.egress}); set SOVCTX_ALLOW_REMOTE=1 to allow it"
        )


def choose(name: str | None = None, probe=_reachable) -> Provider | None:
    """Explicit SOVCTX_PROVIDER wins. Otherwise the first local option that is configured or answering, then remote
    options only if they are both configured and allowed. Never silently falls back from local to remote."""
    reg = registry()
    name = name or os.environ.get("SOVCTX_PROVIDER")
    if not name and os.environ.get("SOVCTX_LLM_URL") and not reg["openai-compat"].local:
        check_allowed(reg["openai-compat"])  # a remote URL was configured on purpose: refuse loudly rather than skip it
    if name:
        if name not in reg:
            raise KeyError(f"unknown provider {name!r}; known: {', '.join(reg)}")
        check_allowed(reg[name])
        return reg[name]
    for n in AUTO_ORDER:
        p = reg[n]
        if p.local and (configured(p) or (p.kind == "openai" and n != "openai-compat" and probe(p.base_url))):
            return p
    if os.environ.get("SOVCTX_ALLOW_REMOTE") == "1":
        for n in AUTO_ORDER:
            p = reg[n]
            if not p.local and configured(p):
                return p
    return None


# ------------------------------------------------------------------------------------------------------------ requests
def request_body(
    p: Provider, model: str, system: str, messages: list, schema: dict, seed=None, temperature=0.7, max_tokens=320
):
    """Build the provider-specific body that forces one JSON object matching `schema`."""
    if p.kind == "anthropic":
        return {
            "model": model,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "system": system,
            "messages": messages,
            "output_config": {"format": {"type": "json_schema", "schema": schema}},
        }
    fmt = (
        {"type": "json_schema", "json_schema": {"name": "action", "strict": True, "schema": schema}}
        if p.schema_mode == "json_schema"
        else {"type": "json_object"}
    )
    body = {
        "model": model,
        "messages": [{"role": "system", "content": system}, *messages],
        "temperature": temperature,
        "max_tokens": max_tokens,
        "response_format": fmt,
        **json.loads(json.dumps(p.extra_body)),
    }
    if seed is not None:
        body["seed"] = seed
    return body


def headers(p: Provider) -> dict:
    h = {"Content-Type": "application/json"}
    key = os.environ.get(p.key_env, "") if p.key_env else ""
    if p.kind == "anthropic":
        h.update({"x-api-key": key, "anthropic-version": "2023-06-01"})
    elif key:
        h["Authorization"] = f"Bearer {key}"
    return h


def endpoint(p: Provider) -> str:
    return p.base_url + ("/v1/messages" if p.kind == "anthropic" else "/chat/completions")


def parse_action(text: str) -> dict:
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        return {"tool": "invalid", "args": {"raw": (text or "")[:200]}}
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return {"tool": "invalid", "args": {"raw": m.group(0)[:200]}}


def read_response(p: Provider, r: dict):
    if p.kind == "anthropic":
        text = "".join(b.get("text", "") for b in r.get("content", []))
        u = r.get("usage", {})
        return parse_action(text), {"in": u.get("input_tokens", 0), "out": u.get("output_tokens", 0)}
    u = r.get("usage", {})
    return parse_action(r["choices"][0]["message"]["content"]), {
        "in": u.get("prompt_tokens", 0),
        "out": u.get("completion_tokens", 0),
    }


class Client:
    """HTTP client for every non-GGUF provider. `act` returns (action dict, usage dict)."""

    def __init__(self, p: Provider, model: str | None = None, timeout=300):
        check_allowed(p)
        self.p, self.timeout = p, timeout
        self.model_name = model or os.environ.get(p.model_env) or p.default_model
        self.name = p.name

    def act(self, system, messages, schema, seed=None):
        body = request_body(self.p, self.model_name, system, messages, schema, seed=seed)
        r, _ = calls.guarded_post(
            endpoint(self.p),
            body,
            headers(self.p),
            provider=self.p.name,
            model=self.model_name,
            stage="harness",
            timeout=self.timeout,
            allow_remote=True,  # check_allowed() in __init__ already enforced SOVCTX_ALLOW_REMOTE for this provider
        )
        return read_response(self.p, r)


def describe() -> list[dict]:
    """Matrix for docs and `python3 -m sovharness.providers`: no keys, only whether one is set."""
    out = []
    for p in registry().values():
        out.append(
            {
                "provider": p.name,
                "local": p.local,
                "egress": p.egress,
                "endpoint": p.base_url or "in process",
                "structured_output": p.schema_mode,
                "key_set": bool(p.key_env and os.environ.get(p.key_env)),
                "allowed_now": p.local or os.environ.get("SOVCTX_ALLOW_REMOTE") == "1",
                "note": p.note,
            }
        )
    return out


if __name__ == "__main__":
    for row in describe():
        print(json.dumps(row))
