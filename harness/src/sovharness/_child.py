"""Child process for code mode. argv: db, sovctx src dir, harness src dir, max_rows. Program on stdin. Prints one JSON line
(an envelope or an error object, envelope.py). The store is opened read-only by the engine."""

import ast
import builtins
import io
import json
import sys
import time

sys.path[:0] = [sys.argv[2], sys.argv[3]]

import relate  # noqa: E402
from sovharness.codemode import OUT_CAP, SAFE_BUILTINS  # noqa: E402
from sovharness.envelope import classify_exception, err, ok  # noqa: E402
from sovharness.graphapi import GraphAPI  # noqa: E402

from sovctx import queries as q  # noqa: E402


def open_ro(path, attempts=40, delay=0.05):
    for i in range(attempts):
        try:
            return relate.connect(str(path), read_only=True)
        except relate.Error as e:
            if "locked" not in str(e).lower() or i == attempts - 1:
                raise
            time.sleep(delay * (1 + i % 5))


def main():
    req = json.loads(sys.stdin.read())
    code, params = req["code"], req.get("params") or {}
    max_rows = int(sys.argv[4]) if len(sys.argv) > 4 else 100
    buf = io.StringIO()

    def _print(*a, **k):
        if buf.tell() < 4000:
            buf.write(" ".join(str(x) for x in a) + "\n")

    safe = {n: getattr(builtins, n) for n in SAFE_BUILTINS}
    safe["print"] = _print
    tree = ast.parse(code, mode="exec")
    last = None
    if tree.body and isinstance(tree.body[-1], ast.Expr):  # last expression is the result, like a notebook cell
        last = ast.Expression(tree.body.pop().value)
    conn = None
    # exec/eval are the point of code mode: the program already passed codemode.check (AST allowlist) and runs with
    # allowlisted builtins only, in this rlimited child, against a read-only API on a read-only engine open.
    try:
        conn = open_ro(sys.argv[1])
        env = {"__builtins__": safe, "g": GraphAPI(conn), "params": json.loads(json.dumps(params))}
        exec(compile(tree, "<program>", "exec"), env)
        value = eval(compile(last, "<program>", "eval"), env) if last else env.get("result")
        note = (
            []
            if (last or "result" in env)
            else ["program set no `result` and did not end in an expression; result is null"]
        )
        out = ok(value, max_rows, note)
        if len(json.dumps(out, default=str)) > OUT_CAP:
            out = err(
                "validation_error",
                "output",
                f"result is {len(json.dumps(value, default=str))} bytes; cap {OUT_CAP}",
                "return a smaller summary (counts, top-k, ids only)",
            )
        elif buf.getvalue():
            out["stdout"] = buf.getvalue()[:4000]
    except q.QueryError as e:
        out = err("validation_error", "argument", str(e), e.hint)
    except relate.Error as e:
        out = classify_exception(e)
    except Exception as e:  # program bugs come back as readable errors with the program line
        tb = sys.exc_info()[2]
        line = None
        while tb:
            if tb.tb_frame.f_code.co_filename == "<program>":
                line = tb.tb_lineno
            tb = tb.tb_next
        out = err(
            "validation_error",
            "runtime",
            f"{type(e).__name__}: {e}"[:400],
            "methods return lists of dicts; see sovctx_api",
            line=line,
        )
    finally:
        if conn is not None:
            conn.close()
    sys.stdout.write(json.dumps(out, default=str) + "\n")


main()
