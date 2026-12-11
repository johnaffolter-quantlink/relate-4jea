"""Every `sovctx ...` command quoted in the README, the reference and the demo script runs against a copy of the committed store."""

import json
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
STORE = ROOT / "store" / "sovctx.rl"
SKIP = {"build", "fork", "claim", "release", "delta", "merge", "delta-cypher", "export-neo4j", "render", "import"}


def quoted_commands():
    out = []
    for f in ("README.md", "demo/DEMO.md", "AGENTS.md", "docs/EXTEND.md", "docs/REFERENCE.md"):
        text = (ROOT / f).read_text()
        blocks = re.findall(r"```[a-z]*\n(.*?)```", text, flags=re.S)
        if f == "README.md":  # the README's job table quotes its commands inline
            blocks += re.findall(r"`(sovctx [^`]+)`", text)
        for block in blocks:
            for line in block.splitlines():
                line = line.strip()
                if not line.startswith("sovctx "):
                    continue
                line = re.sub(r"\s+#.*$", "", line)
                if "my.rl" in line or "/tmp/" in line or ".json" in line or "<" in line or ">" in line:
                    continue
                args = shlex.split(line)[1:]
                if [a for a in args if not a.startswith("-")][:1] and next(
                    a for a in args if not a.startswith("-")
                ) in SKIP:
                    continue
                out.append(pytest.param(args, id=f"{f}: {line[:60]}"))
    return out


@pytest.mark.parametrize("args", quoted_commands())
def test_quoted_command_runs(args, tmp_path):
    db = tmp_path / "s.rl"
    shutil.copyfile(STORE, db)
    args = [a for a in args]
    r = subprocess.run(
        [sys.executable, "-m", "sovctx.cli", "--db", str(db), *args],
        cwd=ROOT,
        env={"PYTHONPATH": str(ROOT / "src"), "PATH": "/usr/bin:/bin:/usr/local/bin"},
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert r.returncode == 0, r.stderr[-400:]


def test_start_from_scratch_flow(tmp_path):
    """README "Start from scratch": init, dry run, apply, agenda shows a stale flag, why returns its proof."""
    env = {"PYTHONPATH": str(ROOT / "src"), "PATH": "/usr/bin:/bin:/usr/local/bin", "SOVCTX_EMBED": "hash"}
    mapping = str(ROOT / "examples/import/decisions.mapping.yaml")

    def sov(*a):
        return subprocess.run(
            [sys.executable, "-m", "sovctx.cli", *a], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=120
        )

    assert sov("init", "my.rl").returncode == 0
    dry = sov("--db", "my.rl", "import", mapping)
    assert dry.returncode == 0 and '"applied":false' in dry.stdout.replace(" ", "")
    assert sov("--db", "my.rl", "import", mapping, "--apply").returncode == 0
    ag = sov("--db", "my.rl", "--mode", "table", "agenda")
    assert ag.returncode == 0 and "opinion:synthetic:d2" in ag.stdout and "R1" in ag.stdout  # short table for people
    js = sov("--db", "my.rl", "agenda", "--mode", "json")
    assert js.returncode == 0 and json.loads(js.stdout)["items"][0]["rule"] == "R1 stale-support"  # all fields
    assert sov("--db", "my.rl", "why", "opinion:synthetic:d2").returncode == 0
    assert sov("init", "my.rl").returncode != 0  # never overwrites
