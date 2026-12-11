"""Keep a store file safe somewhere else, on any provider that can hold bytes under a key.

A Relate store is one file, so persistence is "put the file, remember its hash, check the hash when it comes back".
`push` stores the file under its own SHA-256 (content-addressed: the same bytes are never uploaded twice) and writes a small
`<name>.latest.json` pointer; `pull` reads the pointer, fetches that object and refuses it when it does not hash to the
recorded value (`sovctx.integrity`). Nothing is overwritten and nothing is deleted, so an older store is one pointer edit away.

Write-ahead log, as Yjs persistence providers keep it: besides the snapshot, `log_append` stores each agent's delta (its
update) as its own object under `updates/<hash>.jsonl` and adds it to `updates.json`, a set that only grows. `restore`
pulls the snapshot, then replays every update through `fork.merge`, which is idempotent and order-free, so a replay after a
crash, or twice, ends in the same store. `compact` writes a new snapshot of the merged state and records how many updates it
covers; older updates stay (nothing is deleted), the pointer just says where replay can start.

Providers (a URL scheme each):
  file:///path or a plain path   a folder: a mounted disk, NFS, a synced Dropbox/Drive folder
  s3://bucket/prefix             Amazon S3, and any S3-compatible service through `endpoint_url`:
                                 Cloudflare R2, Google Cloud Storage (interoperability), Backblaze B2, MinIO, Vercel Blob (S3 API)
Credentials come from the provider's own environment (`AWS_*`, or `SOVCTX_S3_ENDPOINT` for a non-AWS service); none is stored here.
A writer must have the store closed: copy the file at rest, never while a process holds it open.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
from pathlib import Path
from urllib.parse import urlparse

from . import integrity


class FileBackend:
    def __init__(self, root):
        self.root = Path(root)

    def put(self, key, src):
        dest = self.root / key
        dest.parent.mkdir(parents=True, exist_ok=True)
        if not dest.exists():
            shutil.copyfile(src, dest)

    def put_text(self, key, text):
        dest = self.root / key
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(text, encoding="utf-8")

    def get(self, key, dest):
        shutil.copyfile(self.root / key, dest)

    def get_text(self, key):
        return (self.root / key).read_text(encoding="utf-8")

    def has(self, key):
        return (self.root / key).exists()


class S3Backend:
    """boto3 is optional (`pip install boto3`); `client` may be passed in, which is how the tests run without a network."""

    def __init__(self, bucket, prefix="", client=None):
        if client is None:
            import boto3  # noqa: PLC0415

            client = boto3.client("s3", endpoint_url=os.environ.get("SOVCTX_S3_ENDPOINT") or None)
        self.c, self.bucket, self.prefix = client, bucket, prefix.strip("/")

    def _k(self, key):
        return f"{self.prefix}/{key}" if self.prefix else key

    def put(self, key, src):
        if not self.has(key):
            self.c.upload_file(str(src), self.bucket, self._k(key))

    def put_text(self, key, text):
        self.c.put_object(Bucket=self.bucket, Key=self._k(key), Body=text.encode("utf-8"))

    def get(self, key, dest):
        self.c.download_file(self.bucket, self._k(key), str(dest))

    def get_text(self, key):
        return self.c.get_object(Bucket=self.bucket, Key=self._k(key))["Body"].read().decode("utf-8")

    def has(self, key):
        try:
            self.c.head_object(Bucket=self.bucket, Key=self._k(key))
            return True
        except Exception:  # noqa: BLE001 (boto3's ClientError for a missing key; any other error also means "not usable")
            return False


def backend(url, client=None):
    u = urlparse(str(url))
    if u.scheme in ("", "file"):
        return FileBackend(u.path if u.scheme else url)
    if u.scheme == "s3":
        return S3Backend(u.netloc, u.path, client)
    raise ValueError(f"unknown storage scheme {u.scheme!r}: use a folder, file:// or s3://")


def push(store, url, name="sovctx", client=None):
    """Upload the store under its hash and move the `<name>.latest.json` pointer to it. Returns the pointer."""
    store = Path(store)
    h = integrity.store_hash(store)
    b = backend(url, client)
    b.put(f"objects/{h}.rl", store)
    pointer = {"name": name, "hash": h, "bytes": store.stat().st_size}
    b.put_text(f"{name}.latest.json", json.dumps(pointer, sort_keys=True) + "\n")
    return pointer


def pull(url, dest, name="sovctx", client=None):
    """Fetch the store the pointer names into `dest`; ValueError (and no file left) when the bytes do not hash to the pointer."""
    b = backend(url, client)
    pointer = json.loads(b.get_text(f"{name}.latest.json"))
    dest = Path(dest)
    with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False, suffix=".part") as tmp:
        part = Path(tmp.name)
    try:
        b.get(f"objects/{pointer['hash']}.rl", part)
        got = integrity.store_hash(part)
        if got != pointer["hash"]:
            raise ValueError(f"fetched object hashes to {got}, not the recorded {pointer['hash']}: refusing it")
        part.replace(dest)
    finally:
        part.unlink(missing_ok=True)
    return pointer


def _updates(b):
    try:
        return json.loads(b.get_text("updates.json"))
    except (FileNotFoundError, KeyError, Exception):  # noqa: BLE001 (no log yet on this provider: an empty set)
        return []


def log_append(records, url, client=None):
    """Store one delta as an immutable, content-addressed update and add it to the log. Appending it twice is a no-op."""
    body = "".join(json.dumps(r, sort_keys=True, default=str) + "\n" for r in records)
    h = hashlib.sha256(body.encode("utf-8")).hexdigest()[:16]
    b = backend(url, client)
    b.put_text(f"updates/{h}.jsonl", body)
    seen = _updates(b)
    if h not in seen:
        b.put_text("updates.json", json.dumps(sorted([*seen, h])) + "\n")
    return h


def restore(url, dest, name="sovctx", client=None):
    """Snapshot, then every logged update replayed on top. Returns the pointer and how many records were applied."""
    from . import fork
    from .db import open_store

    b = backend(url, client)
    pointer = pull(url, dest, name, client)
    applied = 0
    with open_store(dest) as c:
        for h in _updates(b):
            recs = [json.loads(line) for line in b.get_text(f"updates/{h}.jsonl").splitlines() if line.strip()]
            applied += fork.merge(c, recs)["added"]
    return pointer, applied


def compact(store, url, name="sovctx", client=None):
    """After replaying the log into `store`, write it as the new snapshot and note how many updates it covers."""
    pointer = push(store, url, name, client)
    b = backend(url, client)
    pointer["covers_updates"] = len(_updates(b))
    b.put_text(f"{name}.latest.json", json.dumps(pointer, sort_keys=True) + "\n")
    return pointer
