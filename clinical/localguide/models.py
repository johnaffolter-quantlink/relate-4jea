"""Local model backends. Nothing here may reach a non-loopback host."""

from __future__ import annotations

import hashlib
import ipaddress
import json
import math
import os
import re
import socket
import urllib.request
from urllib.parse import urlparse


class NetworkPolicyError(RuntimeError):
    pass


def assert_local(url: str) -> None:
    """Refuse any endpoint that doesn't resolve to a loopback address."""
    host = urlparse(url).hostname or ""
    try:
        addrs = {ai[4][0] for ai in socket.getaddrinfo(host, None)}
    except socket.gaierror as e:
        raise NetworkPolicyError(f"cannot resolve {host!r}") from e
    if not addrs or not all(ipaddress.ip_address(a.split("%")[0]).is_loopback for a in addrs):
        raise NetworkPolicyError(f"{url} is not loopback; localguide is local-only")


# ---- embedders ----------------------------------------------------------------
class HashEmbedder:
    """Deterministic bag-of-words embedder for tests and CI (no model download)."""

    def __init__(self, dim: int = 256):
        self.dim = dim

    def _vec(self, text: str) -> list[float]:
        v = [0.0] * self.dim
        for tok in re.findall(r"[a-z0-9]+", text.lower()):
            h = int(hashlib.md5(tok.encode()).hexdigest(), 16)
            v[h % self.dim] += 1.0 if (h >> 8) & 1 else -1.0
        n = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / n for x in v]

    def embed_documents(self, texts, titles=None):
        return [self._vec(t) for t in texts]

    def embed_query(self, text):
        return self._vec(text)


class EmbeddingGemma2:
    """EmbeddingGemma 2 via sentence-transformers, run fully offline.

    Weights must already be on disk (download once, then HF_HUB_OFFLINE=1 is enforced).
    Matryoshka truncation to `dim` (128/256/512/768) keeps the vector table small.
    """

    QUERY_PREFIX = "task: search result | query: "

    def __init__(self, model_path: str = "google/embeddinggemma-2", dim: int = 256):
        os.environ["HF_HUB_OFFLINE"] = "1"
        os.environ["TRANSFORMERS_OFFLINE"] = "1"
        from sentence_transformers import SentenceTransformer

        self.dim = dim
        self.model = SentenceTransformer(model_path, truncate_dim=dim)

    def embed_documents(self, texts, titles=None):
        titles = titles or ["none"] * len(texts)
        inputs = [f"title: {t} | text: {x}" for t, x in zip(titles, texts)]
        return self.model.encode(inputs, normalize_embeddings=True).tolist()

    def embed_query(self, text):
        return self.model.encode(self.QUERY_PREFIX + text, normalize_embeddings=True).tolist()


# ---- generators ---------------------------------------------------------------
class OllamaGenerator:
    """Chat with a locally served model (MedGemma 2, Gemma 4) through Ollama on loopback."""

    def __init__(self, base_url: str = "http://127.0.0.1:11434", timeout: float = 120):
        assert_local(base_url)
        self.base_url, self.timeout = base_url, timeout

    def generate(self, model: str, system: str, prompt: str) -> str:
        body = json.dumps(
            {
                "model": model,
                "stream": False,
                "options": {"temperature": 0},
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
            }
        ).encode()
        req = urllib.request.Request(f"{self.base_url}/api/chat", body, {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            return json.loads(r.read())["message"]["content"]

    def chat(self, model: str, messages: list[dict], tools: list[dict]) -> dict:
        """One tool-calling turn. Returns the assistant message (may contain tool_calls)."""
        body = json.dumps(
            {
                "model": model,
                "stream": False,
                "options": {"temperature": 0},
                "messages": messages,
                "tools": [{"type": "function", "function": t} for t in tools],
            }
        ).encode()
        req = urllib.request.Request(f"{self.base_url}/api/chat", body, {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            return json.loads(r.read())["message"]


class ExtractiveGenerator:
    """Model-free fallback: restates the cited context lines. Used in tests and when no model is running."""

    def generate(self, model: str, system: str, prompt: str) -> str:
        ctx = prompt.split("CONTEXT:\n", 1)[-1].split("\n\nQUESTION:", 1)[0]
        lines = [l for l in ctx.splitlines() if l.startswith("[")]
        return "\n".join(lines[:6]) if lines else "I don't have records that answer this."
