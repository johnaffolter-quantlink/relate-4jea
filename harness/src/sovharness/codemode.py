"""Code mode: run a short agent-written Python program against the read-only graph API `g` and return only its result.

Boundary (in order of strength): the API exposes no writes; the program runs in a separate `python3 -I` process with CPU, memory and wall
limits (macOS uses sampled resident memory instead of RLIMIT_AS); imports, dunder names/attributes, str.format and non-allowlisted builtins are rejected before anything runs. The AST rules are
defense in depth, not an isolation guarantee (no network namespace here).

The store is opened with relate.connect(read_only=True): the engine itself refuses writes (exit-code class validation_error).
Output follows Relate's agent contract (envelope.py): success = envelope with rows/rowCap/notifications/timings, failure = error object.
Use: check(code) -> list of problems; run(code, db, timeout_s, max_rows) -> envelope or {"error": {...}}.
"""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from .envelope import ROW_CAP, err

HERE = Path(__file__).resolve()
CHILD = HERE.parent / "_child.py"


def find_sovctx_src(start: Path = HERE) -> Path:
    """sovctx's src dir for either layout: harness beside sovctx (relate-hack/harness) or inside it (sovctx/harness, sovctx/src/sovharness)."""
    if os.environ.get("SOVCTX_SRC"):
        return Path(os.environ["SOVCTX_SRC"])
    for p in start.parents:
        for cand in (p / "src", p / "sovctx" / "src"):
            if (cand / "sovctx" / "__init__.py").exists():
                return cand
    raise RuntimeError("sovctx source not found; set SOVCTX_SRC")


SOVCTX_SRC = find_sovctx_src()

SAFE_BUILTINS = (
    "abs all any bool dict enumerate filter float int isinstance len list map max min print range reversed round set sorted str sum tuple zip"
).split()
BANNED_ATTRS = {
    "format",
    "format_map",
    "mro",
    "gi_frame",
    "gi_code",
    "f_globals",
    "f_locals",
    "f_back",
    "cr_frame",
    "tb_frame",
}
BANNED_NODES = (
    ast.Import,
    ast.ImportFrom,
    ast.Global,
    ast.Nonlocal,
    ast.ClassDef,
    ast.AsyncFunctionDef,
    ast.Await,
    ast.Yield,
    ast.YieldFrom,
    ast.Try,
)
MAX_CODE = 4000
OUT_CAP = 24000  # bytes (~6K tokens); Anthropic tool guidance caps responses near 25K tokens
CPU_S = 10
WALL_S = 25
MEM_BYTES = 1_500_000_000


def check(code: str) -> list[str]:
    """Static rules. Returns problems; empty means the program may run."""
    if len(code) > MAX_CODE:
        return [f"program is {len(code)} chars; limit {MAX_CODE}. Return less, loop in code instead of unrolling."]
    try:
        tree = ast.parse(code, mode="exec")
    except SyntaxError as e:
        return [f"syntax error line {e.lineno}: {e.msg}"]
    probs = []
    for n in ast.walk(tree):
        if isinstance(n, BANNED_NODES):
            probs.append(
                f"line {n.lineno}: {type(n).__name__} not allowed (no imports, classes, try, async, generators; `g` is already bound)"
            )
        elif isinstance(n, ast.Name) and n.id.startswith("_"):
            probs.append(f"line {n.lineno}: name {n.id!r} not allowed (leading underscore)")
        elif isinstance(n, ast.Attribute) and (n.attr.startswith("_") or n.attr in BANNED_ATTRS):
            probs.append(f"line {n.lineno}: attribute .{n.attr} not allowed")
        elif (
            isinstance(n, ast.Call)
            and isinstance(n.func, ast.Name)
            and n.func.id
            in {
                "eval",
                "exec",
                "compile",
                "open",
                "getattr",
                "setattr",
                "delattr",
                "globals",
                "locals",
                "vars",
                "type",
                "super",
                "breakpoint",
                "input",
                "help",
                "dir",
                "id",
                "memoryview",
                "object",
            }
        ):
            probs.append(f"line {n.lineno}: builtin {n.func.id}() not allowed; allowed: {' '.join(SAFE_BUILTINS)}")
    return probs


def _limits():
    import resource

    resource.setrlimit(resource.RLIMIT_CPU, (CPU_S, CPU_S))
    if sys.platform != "darwin":
        resource.setrlimit(resource.RLIMIT_AS, (MEM_BYTES, MEM_BYTES))
    resource.setrlimit(resource.RLIMIT_NPROC, (0, 0)) if os.environ.get("SOVCTX_NPROC0") else None


def _mac_run(argv, request, timeout_s):
    """macOS rejects RLIMIT_AS; sample RSS every 50 ms, failing closed if ps fails.

    CPU remains kernel limited. RSS may briefly exceed the cap between samples;
    this is a resource bound for local code mode, not an isolation guarantee.
    """
    deadline = time.monotonic() + timeout_s
    with subprocess.Popen(
        argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, preexec_fn=_limits
    ) as child:
        pending = request
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                child.kill()
                child.communicate()
                raise subprocess.TimeoutExpired(argv, timeout_s)
            try:
                stdout, stderr = child.communicate(input=pending, timeout=min(0.05, remaining))
                return subprocess.CompletedProcess(argv, child.returncode, stdout, stderr)
            except subprocess.TimeoutExpired:
                pending = None
            try:
                sample = subprocess.run(
                    ["/bin/ps", "-o", "rss=", "-p", str(child.pid)], capture_output=True, text=True, timeout=1
                )
                if child.poll() is not None:
                    continue
                if sample.returncode != 0 or not sample.stdout.strip():
                    raise OSError("child memory could not be measured")
                if int(sample.stdout.strip()) * 1024 > MEM_BYTES:
                    child.kill()
                    child.communicate()
                    return subprocess.CompletedProcess(argv, -9, "", "memory limit exceeded")
            except (OSError, ValueError, subprocess.TimeoutExpired):
                child.kill()
                child.communicate()
                raise OSError("memory monitor failed; program stopped") from None


def run(
    code: str, db: str | Path, timeout_s: float = WALL_S, max_rows: int = ROW_CAP, params: dict | None = None
) -> dict:
    """Run a program and count it in the shared agent meter (sovctx.meter): one row per run, with milliseconds and whether it failed."""
    t = time.perf_counter()
    res = _run(code, db, timeout_s, max_rows, params)
    try:  # metering must never change what a run returns
        src = str(find_sovctx_src())
        if src not in sys.path:
            sys.path.insert(0, src)
        from sovctx import meter

        meter.record("codemode", "run", chars_in=len(code), ms=(time.perf_counter() - t) * 1000, ok="error" not in res)
    except Exception:
        pass
    return res


def _run(
    code: str, db: str | Path, timeout_s: float = WALL_S, max_rows: int = ROW_CAP, params: dict | None = None
) -> dict:
    """`params` is bound as a read-only dict named `params` (values passed as data, never spliced into the program)."""
    probs = check(code)
    if probs:
        return err(
            "validation_error",
            "program",
            "program rejected: " + "; ".join(probs),
            "fix the listed lines; sovctx_api lists g methods",
            problems=probs,
        )
    timeout_s = max(1.0, min(float(timeout_s), WALL_S))
    t = time.time()
    argv = [sys.executable, "-I", str(CHILD), str(db), str(SOVCTX_SRC), str(HERE.parents[1]), str(int(max_rows))]
    request = json.dumps({"code": code, "params": params or {}})
    try:
        p = (
            _mac_run(argv, request, timeout_s)
            if sys.platform == "darwin"
            else subprocess.run(
                argv,
                input=request,
                capture_output=True,
                text=True,
                timeout=timeout_s,
                preexec_fn=_limits if os.name == "posix" else None,
            )
        )
    except subprocess.TimeoutExpired:
        return err(
            "timeout",
            "execution",
            f"program timed out after {timeout_s:g}s",
            "narrow the loop (limit=, fewer ids) or use one g.cypher aggregate",
        )
    except (OSError, subprocess.SubprocessError) as e:
        return err("fatal_error", "resource", str(e)[:400], "program stopped; check local resource limits")
    ms = round((time.time() - t) * 1000, 1)
    line = (p.stdout or "").strip().splitlines()[-1:]
    if not line:
        if p.returncode in (-9, -24):  # SIGKILL from RLIMIT_AS / SIGXCPU from RLIMIT_CPU
            return err(
                "timeout" if p.returncode == -24 else "fatal_error",
                "resource",
                f"program stopped by {'CPU' if p.returncode == -24 else 'memory'} limit",
                "aggregate in Cypher instead of Python; return less",
            )
        tail = (p.stderr or "").strip().splitlines()[-1:] or [f"child exited {p.returncode}"]
        kind = "resource" if p.returncode < 0 else "internal"
        return err(
            "timeout" if p.returncode < 0 else "fatal_error",
            kind,
            tail[0][:400],
            "CPU or memory limit hit; aggregate in Cypher" if p.returncode < 0 else "read message",
        )
    out = json.loads(line[0])
    if "timings" in out:
        out["timings"]["elapsed_ms"] = ms
    return out
