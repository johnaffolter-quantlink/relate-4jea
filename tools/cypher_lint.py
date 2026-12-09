#!/usr/bin/env python3
"""Lint every Cypher statement in the repo against relate-db 1.6.0.

Each statement runs under EXPLAIN on a throwaway copy of the committed store, so nothing is written and the
planner sees the real labels, types and indexes. Findings:

  error    parse/semantic error, APOC or GDS use, USE of a namespace other than neo4j/system
  deprecated  engine deprecation notifications (id(), db.index.*), plus db.index.* seen by static scan
  perf     03C91 missing index, 03N90 cartesian product
  info     other engine notifications, and GQL forms that read better (see HINTS)

Sources: Python string literals (ast), .cypher files, fenced cypher blocks and inline code in Markdown,
pack.json "query" fields, JS/HTML template strings in explorer/wasm_template.html.
Statements built from fragments at run time (f-strings, ${...}) get each placeholder replaced by a stand-in
that keeps them parseable; if no stand-in works the statement is reported as `dynamic`, not as an error.

Usage: python3 tools/cypher_lint.py [--root .] [--db store/sovctx.rl] [--json] [--strict]
Exit 1 when any error or deprecation is found (--strict also fails on perf findings not in the allowlist).
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import shutil
import sys
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path

# Case-sensitive on purpose: the repo writes keywords in uppercase (AGENTS.md), and prose such as "return a smaller summary" must not match.
CY_START = re.compile(
    r"^\s*(EXPLAIN\s+|PROFILE\s+)?(USE\s+\S+\s+)?("
    r"(MATCH|OPTIONAL\s+MATCH|CREATE|MERGE)\s*\(|(MATCH|OPTIONAL\s+MATCH)\s+\w+\s*=|"
    r"UNWIND\s+[\[$\w]|CALL\s+(\{|[\w.]+\s*\()|RETURN\s+\S|WITH\s+\S+|SHOW\s+[A-Z]|"
    r"(CREATE|DROP)\s+((OR\s+REPLACE\s+)?(RANGE\s+|VECTOR\s+|FULLTEXT\s+|TEXT\s+)?(INDEX|CONSTRAINT)|DATABASE)\b)",
)
CY_BODY = re.compile(r"\b(RETURN|SET|DELETE|YIELD|CREATE|MERGE|SHOW|DROP)\b|\(\s*\w*\s*:\s*\w+", re.I)
APOC_GDS = re.compile(r"\b(apoc|gds)\.[A-Za-z_]+(\.[A-Za-z_]+)*", re.I)
USE_RE = re.compile(r"^\s*(?:EXPLAIN\s+|PROFILE\s+)?USE\s+(`[^`]+`|[\w.]+)", re.I)
DEPRECATED_STATIC = re.compile(r"\bdb\.index\.(vector|fulltext)\.\w+|\bdb\.create\.set\w+Property\b|\bid\s*\(", re.I)
OK_NAMESPACES = {"neo4j", "system"}
SELF_TESTS = {
    "tools/cypher_lint.py",
    "tests/test_cypher_lint.py",
    "tests/test_cypher_guard.py",
    "tests/test_query_templates.py",
}
SKIP_FILES = {"ontology/schema.cypher"}  # documentation of the model, not executable
# clinical/ is a self-contained lens with its own schema and tests; it is not run against the sovctx store.
SKIP_DIRS = {"clinical", ".git", "__pycache__", ".venv", "node_modules", "store", "corpus", "bench/out", "judges"}

# GQL-era forms that say the same thing more directly. Advisory only.
HINTS = [
    (re.compile(r"\b(shortestPath|allShortestPaths)\s*\(", re.I), "use `ANY SHORTEST` / `ALL SHORTEST` path selectors"),
    (re.compile(r"\bapoc\.text\.join\b", re.I), "use `string.join(list, sep)`"),
    (re.compile(r"\bdistance\s*\(\s*point", re.I), "use `point.distance(a, b)`"),
    (re.compile(r"reduce\s*\(\s*\w+\s*=\s*''", re.I), "use `string.join(list, sep)` instead of reduce-concatenation"),
    (
        re.compile(r"\bMATCH\b[^{}]*\)\s*WHERE\s+\w+\.\w+\s*=\s*(?:'[^']*'|\$\w+)\s+(?:RETURN|WITH)", re.I),
        "an inline `(n:L WHERE n.k = ...)` or `{k: ...}` filter is shorter",
    ),
]


@dataclass
class Stmt:
    file: str
    line: int
    text: str
    kind: str = "static"  # static | dynamic


@dataclass
class Finding:
    severity: str  # error | deprecated | perf | info | dynamic
    code: str
    file: str
    line: int
    message: str
    statement: str = ""
    remedy: str = ""
    extra: dict = field(default_factory=dict)


def balanced(s: str) -> bool:
    """True when brackets close outside string literals; a cut-off fragment (an `assert "CREATE (:X" in text`) is not a statement."""
    depth, q = 0, None
    for ch in s:
        if q:
            q = None if ch == q else q
        elif ch in "'\"`":
            q = ch
        elif ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
            if depth < 0:
                return False
    return depth == 0 and q is None


def looks_like_cypher(s: str) -> bool:
    s = s.strip()
    return len(s) > 12 and bool(CY_START.match(s)) and bool(CY_BODY.search(s)) and balanced(s.replace("\x00", "x"))


# ---------- extraction ----------


def _docstring_ids(tree: ast.AST) -> set[int]:
    ids = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            body = getattr(node, "body", [])
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                ids.add(id(body[0].value))
    return ids


def _flatten(node: ast.AST):
    """Constant string, f-string, `a + b` or "...".format(...) -> text with NUL where a value is spliced in; else None."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value, False
    if isinstance(node, ast.JoinedStr):
        return "".join(str(v.value) if isinstance(v, ast.Constant) else "\x00" for v in node.values), True
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        a, b = _flatten(node.left), _flatten(node.right)
        if a is None and b is None:
            return None
        ta, tb = (a or ("\x00", True)), (b or ("\x00", True))
        return ta[0] + tb[0], True
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "format":
        base = _flatten(node.func.value)
        if base:
            return re.sub(r"(?<!\{)\{[^{}]*\}(?!\})", "\x00", base[0]).replace("{{", "{").replace("}}", "}"), True
    return None


def extract_python(path: Path, rel: str) -> list[Stmt]:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except SyntaxError:
        return []
    skip = _docstring_ids(tree)
    covered: set[int] = set()
    out: list[Stmt] = []
    for node in ast.walk(tree):  # outermost expression first: ast.walk is breadth-first
        if id(node) in covered or id(node) in skip:
            continue
        if not isinstance(node, (ast.Constant, ast.JoinedStr, ast.BinOp, ast.Call)):
            continue
        flat = _flatten(node)
        if flat is None:
            continue
        for sub in ast.walk(node):
            covered.add(id(sub))
        text, dyn = flat
        if (
            isinstance(node, ast.Constant) and "{{" in text
        ):  # template placeholder {{slot}}: a value spliced in at run time
            text, dyn = re.sub(r"\{\{\w+\}\}", "\x00", text), True
        if not dyn and isinstance(node, ast.Constant):
            text = node.value
        for piece in split_statements(text):
            if looks_like_cypher(piece):
                out.append(Stmt(rel, node.lineno, piece.strip(), "dynamic" if "\x00" in piece else "static"))
    return out


def split_statements(text: str) -> list[str]:
    parts, buf, q = [], [], None
    for ch in text:
        if q:
            buf.append(ch)
            if ch == q:
                q = None
        elif ch in "'\"`":
            q = ch
            buf.append(ch)
        elif ch == ";":
            parts.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
    parts.append("".join(buf))
    return [p for p in parts if p.strip()]


def extract_markdown(path: Path, rel: str) -> list[Stmt]:
    out, lines = [], path.read_text(encoding="utf-8").splitlines()
    i = 0
    while i < len(lines):
        m = re.match(r"^\s*```\s*(cypher|cql|gql)\b", lines[i], re.I)
        if m:
            j = i + 1
            while j < len(lines) and not lines[j].lstrip().startswith("```"):
                j += 1
            block = "\n".join(lines[i + 1 : j])
            for piece in split_statements(re.sub(r"(?m)^\s*//.*$", "", block)):
                if looks_like_cypher(piece):
                    out.append(Stmt(rel, i + 2, piece.strip()))
            i = j
        elif lines[i].lstrip().startswith("```"):
            i += 1
            while i < len(lines) and not lines[i].lstrip().startswith("```"):
                i += 1
        else:
            for m2 in re.finditer(r"`([^`\n]{12,})`", lines[i]):
                if looks_like_cypher(m2.group(1)) and re.search(r"\bRETURN\b", m2.group(1), re.I):
                    out.append(Stmt(rel, i + 1, m2.group(1).strip()))
        i += 1
    return out


def extract_cypher_file(path: Path, rel: str) -> list[Stmt]:
    text = re.sub(r"(?m)//.*$", "", path.read_text(encoding="utf-8"))
    return [Stmt(rel, 1, p.strip()) for p in split_statements(text) if looks_like_cypher(p)]


def extract_json(path: Path, rel: str) -> list[Stmt]:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return []
    out = []

    def walk(o):
        if isinstance(o, dict):
            for k, v in o.items():
                if isinstance(v, str) and k in {"query", "cypher"} and looks_like_cypher(v):
                    out.append(Stmt(rel, 1, v.strip()))
                else:
                    walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)

    walk(doc)
    return out


_JS_STR = re.compile(r"`((?:\\.|[^`\\])*)`|'((?:\\.|[^'\\\n])*)'|\"((?:\\.|[^\"\\\n])*)\"", re.S)


def extract_html(path: Path, rel: str) -> list[Stmt]:
    text = path.read_text(encoding="utf-8")
    out = []
    for m in _JS_STR.finditer(text):
        body = next(g for g in m.groups() if g is not None) if any(g is not None for g in m.groups()) else ""
        if len(body) > 4000 or not looks_like_cypher(body.replace("\\n", "\n")):
            continue
        body = body.replace("\\n", "\n").replace("\\'", "'")
        kind = "static"
        if "${" in body:
            body = re.sub(r"\$\{[^}]*\}", "\x00", body)
            kind = "dynamic"
        line = text.count("\n", 0, m.start()) + 1
        for piece in split_statements(body):
            out.append(Stmt(rel, line, piece.strip(), kind))
    return out


def collect(root: Path) -> list[Stmt]:
    stmts: list[Stmt] = []
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(root).as_posix()
        if rel in SKIP_FILES or any(rel == d or rel.startswith(d + "/") for d in SKIP_DIRS):
            continue
        if rel in SELF_TESTS:  # these files hold deliberately bad statements as fixtures
            continue
        if rel.endswith("standalone.html"):
            continue  # generated from wasm_template.html
        suf = p.suffix.lower()
        try:
            if suf == ".py":
                stmts += extract_python(p, rel)
            elif suf == ".md":
                stmts += extract_markdown(p, rel)
            elif suf in {".cypher", ".cql"}:
                stmts += extract_cypher_file(p, rel)
            elif suf == ".json" and p.name == "pack.json":
                stmts += extract_json(p, rel)
            elif suf in {".html", ".js"}:
                stmts += extract_html(p, rel)
        except UnicodeDecodeError:
            continue
    return stmts


# ---------- checks ----------


def _context_candidates(text: str, i: int) -> list[str]:
    before, after = text[:i].rstrip(" "), text[i + 1 :].lstrip(" ")
    in_quote = (before.count("'") - before.count("\\'")) % 2 == 1
    if in_quote:
        return ["2024-01-01", "x"]
    if before.endswith("{") and after.startswith("}"):
        return ["k: 1", "id: $x"]
    if re.search(r"\{\s*\d*\s*,\s*$", before):
        return ["3", "1"]  # quantifier bound
    if (
        re.match(r"(RETURN|WITH|WHERE|ORDER|OPTIONAL|MATCH|SET|SKIP|LIMIT|UNION|CALL)\b", after, re.I)
        and before.endswith((")", "]", "}"))
        or not before
    ):
        return ["", "WHERE true", "AND true"]  # optional clause spliced in
    if re.search(r"[{,]\s*\w+\s*:\s*$", before):
        return ["'x'", "1"]  # property value
    if text[:i][-1:].isalnum() or text[:i][-1:] == "_":
        return ["x"]  # continues an identifier
    if before.endswith(("$",)):
        return ["x"]
    if before.endswith((":", "|", "&", "!")):
        return ["Statute", "RESTS_ON", "Event"]
    if before.upper().endswith(("WHERE", "AND", "OR")):
        return ["true", "n.id = 1"]
    if before.upper().endswith("SET"):
        return ["n.k = 1"]
    if after.startswith("("):
        return ["count", "toString"]
    if before.endswith((",", "BY")) or after.startswith((",", "AS")):
        return ["n.id", "n"]
    return ["n.id", "n", "1", "Statute", "true", ""]


def instantiate(s: Stmt) -> list[str]:
    """Candidate texts: each splice point (NUL) gets a stand-in from its context; later candidates widen the guess."""
    if "\x00" not in s.text:
        return [s.text]
    spots = [i for i, ch in enumerate(s.text) if ch == "\x00"]
    cands = [_context_candidates(s.text, i) for i in spots]
    out = []
    for k in range(max(len(c) for c in cands)):
        buf, last = [], 0
        for i, c in zip(spots, cands):
            buf.append(s.text[last:i])
            buf.append(c[min(k, len(c) - 1)])
            last = i + 1
        buf.append(s.text[last:])
        out.append("".join(buf))
    return out


def explain(conn, text: str):
    cur = conn.execute("EXPLAIN " + re.sub(r"^\s*EXPLAIN\s+", "", text, flags=re.I))
    cur.fetchall()
    return cur.consume().notifications or []


REL_TYPE = re.compile(r"\[\s*\w*\s*:\s*([\w|]+)")
UPPER_SNAKE = re.compile(r"[A-Z][A-Z0-9_]*")


def _splice_in_literal(text: str) -> bool:
    """True when a run-time value (NUL) sits inside a quoted literal: build it as a parameter instead."""
    for m in re.finditer("\x00", text):
        before = text[: m.start()]
        if (before.count("'") - before.count("\\'")) % 2 == 1:
            return True
    return False


WRITE_START = re.compile(r"\b(CREATE|MERGE|SET)\b", re.I)
NAME_NOTES = {
    "01N50",
    "01N51",
}  # 01N52 (property keys) also fires on map keys such as `r.s` after UNWIND, so it stays info


def python_vocabulary(root: Path) -> set[str]:
    """Identifier-like string constants in the sources: label and relationship lists built at run time (`for rel in ("HAS_RATIONALE", ...)`)."""
    out: set[str] = set()
    for p in (root / "src").rglob("*.py"):
        try:
            tree = ast.parse(p.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError):
            continue
        out.update(
            n.value
            for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and re.fullmatch(r"[A-Za-z_]\w{1,40}", n.value)
        )
    return out


def created_names(stmts: list[Stmt], roots: list[Path]) -> set[str]:
    """Labels, types and property keys that some statement or data pack creates: a name the committed store lacks but these make is not a typo."""
    names: set[str] = set()
    for s in stmts:
        if WRITE_START.search(s.text):
            names.update(re.findall(r"[:|]\s*`?(\w+)`?", s.text))
            names.update(re.findall(r"\.(\w+)\s*(?:\+?=)", s.text))
            names.update(re.findall(r"[{,]\s*(\w+)\s*:", s.text))
    for root in roots:
        for onto in [*root.glob("*.yaml"), *root.glob("*.jsonld"), *root.glob("*.ttl")]:
            names.update(re.findall(r"\w+", onto.read_text(encoding="utf-8", errors="ignore")))
        for jl in root.rglob("*.jsonl"):
            try:
                with jl.open(encoding="utf-8") as fh:
                    for n, line in enumerate(fh):
                        if n > 30000:
                            break
                        d = json.loads(line)
                        names.update(k for k in d)
                        names.update(str(d[k]) for k in ("label", "type") if k in d)
            except (ValueError, OSError):
                continue
    return names


SMALL_LABEL = 200
_sizes: dict[str, int] = {}


def label_size(conn, label: str) -> int:
    if label not in _sizes:
        _sizes[label] = conn.execute(f"MATCH (n:{label}) RETURN count(n) AS c").fetchall()[0]["c"]
    return _sizes[label]


def lint(stmts: list[Stmt], conn, known: set[str] | None = None) -> list[Finding]:
    known = known or set()
    out: list[Finding] = []
    seen: set[tuple] = set()
    for s in stmts:
        key = (s.file, s.line, s.text)
        if key in seen:
            continue
        seen.add(key)
        base = dict(file=s.file, line=s.line, statement=s.text[:300])
        for m in APOC_GDS.finditer(s.text):
            out.append(
                Finding(
                    "error",
                    "APOC_GDS",
                    message=f"{m.group(0)}: relate has no APOC or GDS library",
                    remedy="use a built-in function or a Cypher pattern; see Differences from Neo4j",
                    **base,
                )
            )
        u = USE_RE.match(s.text)
        if u and u.group(1).strip("`").lower() not in OK_NAMESPACES:
            out.append(
                Finding(
                    "error",
                    "USE_NAMESPACE",
                    message=f"USE {u.group(1)}: only neo4j and system exist",
                    remedy="remove the USE clause or one store per graph",
                    **base,
                )
            )
        for m in re.finditer(r"\bdb\.index\.(vector|fulltext)\.\w+", s.text, re.I):
            out.append(
                Finding(
                    "deprecated",
                    "DB_INDEX_PROC",
                    message=f"{m.group(0)} is deprecated",
                    remedy="MATCH (n:L) SEARCH n IN (VECTOR INDEX i FOR $v LIMIT k) SCORE AS score",
                    **base,
                )
            )
        planned, err = None, None
        for text in instantiate(s):
            try:
                planned = explain(conn, text)
                err = None
                break
            except Exception as e:  # relate.Error subclasses
                err = e
                if "preview feature" in str(e):
                    break
        if planned is None:
            if "preview feature" in str(err):
                out.append(
                    Finding(
                        "info",
                        "PREVIEW",
                        message=str(err).splitlines()[0][:200],
                        remedy="opt-in feature; not on the default path",
                        **base,
                    )
                )
            elif s.kind == "dynamic":
                out.append(Finding("dynamic", "NOT_PLANNABLE", message="built at run time; no stand-in parsed", **base))
            else:
                out.append(Finding("error", "PARSE", message=str(err).splitlines()[0][:240], **base))
            continue
        for n in planned:
            code = n.get("gql_status", "")
            cat = n.get("category", "")
            sev = "deprecated" if cat == "DEPRECATION" else "perf" if code in {"03C91", "03N90"} else "info"
            if code == "03C91":
                m = re.search(r"filters :(\w+) ", n.get("description", ""))
                if m and label_size(conn, m.group(1)) <= SMALL_LABEL:
                    sev = "info"  # a scan of a few hundred nodes costs less than an index
            if sev == "perf" and s.file.startswith("tests/"):
                sev = "info"  # fixtures run once
            if code in {"01N60", "00NA0", "01N52"}:  # 01N52: map keys such as r.s after UNWIND also trigger it
                continue  # EXPLAIN without parameters; an index that already exists
            if code in NAME_NOTES:
                m = re.search(r"`([^`]+)`", n.get("description", ""))
                sev = (
                    "info" if m and m.group(1) in known else "error"
                )  # unknown and never created anywhere: typo or stale name
            out.append(Finding(sev, code, message=n.get("description", ""), remedy=n.get("remedy", ""), **base))
        for m in REL_TYPE.finditer(s.text):
            for part in m.group(1).split("|"):
                if part and not UPPER_SNAKE.fullmatch(part):
                    out.append(
                        Finding(
                            "info", "STYLE_REL", message=f"relationship type {part} is not UPPER_SNAKE_CASE", **base
                        )
                    )
        if s.kind == "dynamic" and _splice_in_literal(s.text):
            out.append(
                Finding(
                    "info",
                    "STYLE_PARAM",
                    message="a value is spliced into a string literal",
                    remedy="pass it as a $parameter",
                    **base,
                )
            )
        for rx, hint in HINTS:
            if rx.search(s.text):
                out.append(Finding("info", "GQL_FORM", message=hint, **base))
    return out


def load_allowlist(root: Path) -> dict[str, str]:
    p = root / "tools" / "cypher_lint_allow.json"
    return json.loads(p.read_text()) if p.exists() else {}


SEVERITY_ORDER = ["error", "deprecated", "perf", "dynamic", "info", "allowed"]
TITLES = {
    "error": "Errors",
    "deprecated": "Deprecated",
    "perf": "Performance",
    "dynamic": "Not plannable (built at run time)",
    "info": "Advice",
    "allowed": "Allowed",
}


def _grouped(report: dict, show_info: bool):
    by: dict[str, list[dict]] = {}
    for f in report["findings"]:
        if f["severity"] == "allowed" or (f["severity"] == "info" and not show_info):
            continue
        by.setdefault(f["severity"], []).append(f)
    for sev in SEVERITY_ORDER:
        if sev in by:
            yield sev, sorted(by[sev], key=lambda f: (f["file"], f["line"], f["code"]))


def _summary(report: dict) -> str:
    c = report["counts"]
    parts = [f"{c[k]} {k}" for k in SEVERITY_ORDER if k in c]
    return f"{report['statements']} statements on relate {report['relate']}: " + (", ".join(parts) or "clean")


def render_text(report: dict, show_info: bool) -> str:
    lines: list[str] = []
    for sev, fs in _grouped(report, show_info):
        lines.append(f"{TITLES[sev].upper()} ({len(fs)})")
        for f in fs:
            lines.append(f"  {f['file']}:{f['line']}  {f['code']}  {f['message']}")
            if f["remedy"]:
                lines.append(f"      fix: {f['remedy']}")
        lines.append("")
    lines.append(_summary(report))
    return "\n".join(lines)


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def render_markdown(report: dict, show_info: bool) -> str:
    lines = ["# Cypher lint", "", _summary(report), ""]
    for sev, fs in _grouped(report, show_info):
        lines += [f"## {TITLES[sev]} ({len(fs)})", "", "| Where | Code | Finding | Fix |", "|---|---|---|---|"]
        for f in fs:
            lines.append(f"| `{f['file']}:{f['line']}` | {f['code']} | {_cell(f['message'])} | {_cell(f['remedy'])} |")
        lines.append("")
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--root", default=".")
    ap.add_argument(
        "--extra-root",
        action="append",
        default=None,
        help="more trees to scan (default: ../harvest/packs when present)",
    )
    ap.add_argument("--db", default=None, help="store to copy for planning (default store/sovctx.rl)")
    ap.add_argument("--format", choices=["text", "md", "json"], default="text")
    ap.add_argument("--json", action="store_const", const="json", dest="format", help="same as --format json")
    ap.add_argument("--all", action="store_true", help="also print info findings")
    ap.add_argument("--strict", action="store_true", help="perf findings not in the allowlist also fail")
    a = ap.parse_args(argv)
    root = Path(a.root).resolve()
    db = Path(a.db) if a.db else root / "store" / "sovctx.rl"
    import relate

    tmp = Path(tempfile.mkdtemp(prefix="cylint-")) / "scratch.rl"
    shutil.copyfile(db, tmp)
    conn = relate.connect(str(tmp))
    try:
        extra = [
            Path(x).resolve()
            for x in (a.extra_root if a.extra_root is not None else [root.parent / "harvest" / "packs"])
            if Path(x).exists()
        ]
        sys.path.insert(0, str(root / "src"))
        try:
            from sovctx.ingest import ensure_secondary_indexes

            ensure_secondary_indexes(conn)  # the indexes a fresh build creates; the committed store may predate them
        except ImportError:
            pass
        stmts = collect(root)
        for ex in extra:
            for st in collect(ex):
                st.file = f"harvest/{ex.name}/{st.file}"
                stmts.append(st)
        findings = lint(
            stmts, conn, created_names(stmts, [root / "packs", root / "ontology", *extra]) | python_vocabulary(root)
        )
    finally:
        conn.close()
        shutil.rmtree(tmp.parent, ignore_errors=True)
    allow = load_allowlist(root)
    for f in findings:
        if f"{f.file}:{f.code}" in allow:
            f.severity = "allowed"
            f.extra["reason"] = allow[f"{f.file}:{f.code}"]
    counts: dict[str, int] = {}
    for f in findings:
        counts[f.severity] = counts.get(f.severity, 0) + 1
    report = {
        "relate": relate.__version__,
        "statements": len(stmts),
        "counts": counts,
        "findings": [asdict(f) for f in findings],
    }
    if a.format == "json":
        print(json.dumps(report, indent=1))
    elif a.format == "md":
        print(render_markdown(report, a.all))
    else:
        print(render_text(report, a.all))
    fail = counts.get("error", 0) + counts.get("deprecated", 0) + (counts.get("perf", 0) if a.strict else 0)
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(main())
