"""Text embeddings. Preferred: BAAI/bge-small-en-v1.5 via fastembed (ONNX, local, 384-d). Fallback: offline signed feature hashing (256-d, lexical).

The backend used at build time is recorded in the store (Meta node) so queries embed with the same model.
"""

from __future__ import annotations

import hashlib
import math
import os
import re

MODEL = "BAAI/bge-small-en-v1.5"
_WORD = re.compile(r"[a-z0-9]+")
_fe = None


def split_ident(s: str) -> str:
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", s)
    return re.sub(r"[._:/\-]+", " ", s)


def hash_embed(text: str, dim: int = 256) -> list[float]:
    words = _WORD.findall(text.lower())
    feats = words + [f"{a}_{b}" for a, b in zip(words, words[1:])]
    v = [0.0] * dim
    for f in feats:
        h = int.from_bytes(hashlib.blake2b(f.encode(), digest_size=8).digest(), "big")
        v[h % dim] += 1.0 if (h >> 63) & 1 else -1.0
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [round(x / n, 6) for x in v]


def fastembed_model():
    global _fe
    if _fe is None:
        from fastembed import TextEmbedding

        _fe = TextEmbedding(MODEL)
    return _fe


def have_fastembed() -> bool:
    if os.environ.get("SOVCTX_EMBED") == "hash":
        return False
    try:
        import fastembed  # noqa: F401

        return True
    except ImportError:
        return False


def backend_name() -> str:
    return MODEL if have_fastembed() else "hash-256"


def dim_of(backend: str) -> int:
    return 384 if backend == MODEL else 256


def embed_many(texts: list[str], backend: str) -> list[list[float]]:
    if backend == MODEL:
        return [[round(float(x), 5) for x in v] for v in fastembed_model().embed(texts)]
    return [hash_embed(t) for t in texts]


def embed(text: str, backend: str = "hash-256") -> list[float]:
    return embed_many([text], backend)[0]
