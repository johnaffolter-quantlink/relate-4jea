"""The committed store carries a content hash; opening it for a build or a demo refuses a mismatch.

`store/sovctx.rl.sha256` holds the first 16 hex of the file's SHA-256. `verify` raises ValueError when the file no longer
matches, so a silently edited or half-written store cannot be mistaken for the one the README's numbers came from.
"""

from __future__ import annotations

import hashlib
from pathlib import Path


def store_hash(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()[:16]


def verify(path: str | Path, sidecar: str | Path | None = None) -> str:
    path = Path(path)
    sidecar = Path(sidecar) if sidecar else path.with_name(path.name + ".sha256")
    if not sidecar.exists():
        raise FileNotFoundError(f"no recorded hash at {sidecar}; write it with `python -m sovctx.integrity write`")
    want, got = sidecar.read_text().split()[0], store_hash(path)
    if want != got:
        raise ValueError(f"{path} hashes to {got}, not the recorded {want}: the store changed after it was recorded")
    return got


if __name__ == "__main__":
    import sys

    p = Path(sys.argv[2] if len(sys.argv) > 2 else "store/sovctx.rl")
    if sys.argv[1:2] == ["write"]:
        p.with_name(p.name + ".sha256").write_text(store_hash(p) + "\n")
    print(verify(p))
