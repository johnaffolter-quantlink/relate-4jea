"""A store survives any provider: snapshot by hash, a log of updates, replay in any order, and a mismatch is refused."""

import io
import shutil
from pathlib import Path

import pytest

from sovctx import fork, reason, storage
from sovctx.cli import main
from sovctx.db import open_store

ID = "statute:Tex. Tax Code § 151.051"


class FakeS3:
    """The five calls S3, R2, GCS-interop, B2 and MinIO share, over a dict."""

    def __init__(self):
        self.o = {}

    def upload_file(self, path, bucket, key):
        self.o[(bucket, key)] = Path(path).read_bytes()

    def download_file(self, bucket, key, path):
        Path(path).write_bytes(self.o[(bucket, key)])

    def put_object(self, Bucket, Key, Body):
        self.o[(Bucket, Key)] = Body

    def get_object(self, Bucket, Key):
        return {"Body": io.BytesIO(self.o[(Bucket, Key)])}

    def head_object(self, Bucket, Key):
        if (Bucket, Key) not in self.o:
            raise KeyError(Key)
        return {}


def providers(tmp_path):
    s3 = FakeS3()
    return [("folder", str(tmp_path / "bucket"), None), ("s3", "s3://b/prefix", s3)]


@pytest.fixture()
def base(tmp_path):
    p = tmp_path / "base.rl"
    main(["init", str(p)])
    return p


def a_delta(base, tmp_path, who):
    out = tmp_path / f"{who}.rl"
    fork.fork(base, out, who)
    with open_store(out) as c:
        reason.review(c, ID, "confirmed", f"{who} says so", author=who, at="2026-02-01")
        return fork.delta(c)


def count(path):
    with open_store(path) as c:
        return c.execute("MATCH (d:Disposition) RETURN count(d) AS n").fetchall()[0]["n"]


@pytest.mark.parametrize("kind", [0, 1])
def test_snapshot_log_and_replay_on_any_provider(tmp_path, base, kind):
    _, url, client = providers(tmp_path)[kind]
    ptr = storage.push(base, url, client=client)
    assert storage.push(base, url, client=client) == ptr  # same bytes, same object, nothing new uploaded
    storage.log_append(a_delta(base, tmp_path, "a"), url, client)
    delta_b = a_delta(base, tmp_path, "b")
    h = storage.log_append(delta_b, url, client)
    assert storage.log_append(delta_b, url, client) == h  # the same update twice is one update
    out = tmp_path / "restored.rl"
    _, applied = storage.restore(url, out, client=client)
    assert count(out) >= 2 and applied >= 2
    _, again = storage.restore(url, tmp_path / "again.rl", client=client)
    assert count(tmp_path / "again.rl") == count(out)  # replaying the same log lands in the same place
    # compaction records how many updates the new snapshot covers; nothing is deleted
    done = storage.compact(out, url, client=client)
    assert done["covers_updates"] >= 2 and done["hash"] != ptr["hash"]


@pytest.mark.parametrize("kind", [0, 1])
def test_a_tampered_object_is_refused_and_leaves_no_file(tmp_path, base, kind):
    _, url, client = providers(tmp_path)[kind]
    ptr = storage.push(base, url, client=client)
    key = f"objects/{ptr['hash']}.rl"
    if client is None:
        (Path(url) / key).write_bytes(b"not the store")
    else:
        client.o[("b", f"prefix/{key}")] = b"not the store"
    out = tmp_path / "out.rl"
    with pytest.raises(ValueError, match="refusing"):
        storage.pull(url, out, client=client)
    assert not out.exists() and not list(tmp_path.glob("*.part"))


def test_cli_round_trip_through_a_folder(tmp_path, base):
    bucket = tmp_path / "bk"
    assert main(["--db", str(base), "store-push", str(bucket)]) == 0
    assert main(["store-pull", str(bucket), str(tmp_path / "back.rl")]) == 0
    assert (tmp_path / "back.rl").read_bytes() == base.read_bytes()
    shutil.rmtree(bucket / "objects")
    with pytest.raises(FileNotFoundError):
        storage.pull(str(bucket), tmp_path / "nope.rl")
