"""Keys and providers: one zero-config setup for models and data APIs, with tests, fallbacks and polite rate limits.

    python3 -m sovharness.setup                 status of every row, the active fallback, and the one next step
    python3 -m sovharness.setup test [ID]       one cheap check per row (live if a key is set, else the fallback's real data)
    python3 -m sovharness.setup steps ID        how to get a key for ID
    python3 -m sovharness.setup set ID          paste a key (hidden input) -> ~/.config/sovctx/keys.env, mode 600
    python3 -m sovharness.setup walkthrough ID  open the official key page with Playwright and outline where to click
    add --json to any command for the page / MCP

Rules: nothing needs a key to run the demo. A missing or failing key moves one step down the fallback ladder and says so;
it never raises. Keys live in the environment or a user-only file outside the repo; they are never printed, logged or
returned (only "set, ends ...4f2a"). The walkthrough never types, submits or reads form fields; the person signs up.
Facts (URLs, headers, limits) checked 2026-12-09 against the official pages cited in research/MODELS-GATEWAYS-SKILLS.md.
"""

from __future__ import annotations

import getpass
import json
import os
import stat
import sys
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

KEYS_FILE = Path(os.environ.get("SOVCTX_KEYS_FILE", Path.home() / ".config" / "sovctx" / "keys.env"))
HERE = Path(__file__).resolve()


# ------------------------------------------------------------------------------------------------------- rate limiting
class Polite:
    """Per-host minimum spacing plus Retry-After on 429/503. Shared by every call this process makes."""

    def __init__(self):
        self.lock = threading.Lock()
        self.next_ok: dict[str, float] = {}
        self.per_s: dict[str, float] = {}

    def set(self, host, per_second):
        self.per_s[host] = per_second

    def wait(self, host):
        with self.lock:
            now = time.monotonic()
            t = max(now, self.next_ok.get(host, 0.0))
            self.next_ok[host] = t + 1.0 / self.per_s.get(host, 2.0)
        if t > now:
            time.sleep(t - now)

    def fetch(self, url, headers=None, timeout=8.0, retries=2):
        host = urlparse(url).hostname or ""
        for attempt in range(retries + 1):
            self.wait(host)
            req = urllib.request.Request(url, headers=headers or {})
            try:
                with urllib.request.urlopen(req, timeout=timeout) as r:
                    return r.status, r.read(200_000)
            except urllib.error.HTTPError as e:
                if e.code in (429, 503) and attempt < retries:
                    time.sleep(min(30.0, float(e.headers.get("Retry-After") or 2 ** (attempt + 1))))
                    continue
                return e.code, e.read(2000) if hasattr(e, "read") else b""
        return 0, b""


LIMITER = Polite()


# ------------------------------------------------------------------------------------------------------------- keys
def load_keys(path: Path = None) -> dict:
    """Read the user key file into os.environ without overriding anything already set. Returns names loaded."""
    path = path or KEYS_FILE
    loaded = {}
    if path.exists():
        for line in path.read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                k, v = k.strip(), v.strip().strip('"')
                if k and v and k not in os.environ:
                    os.environ[k] = v
                    loaded[k] = True
    return loaded


def save_key(name: str, value: str, path: Path = None) -> Path:
    path = path or KEYS_FILE
    repo = HERE.parents[3]
    if repo in path.resolve().parents:
        raise ValueError(
            f"refusing to store keys inside the project ({path}); use ~/.config/sovctx/keys.env or an env var"
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [x for x in (path.read_text().splitlines() if path.exists() else []) if not x.startswith(name + "=")]
    lines.append(f"{name}={value}")
    path.write_text("\n".join(lines) + "\n")
    path.chmod(stat.S_IRUSR | stat.S_IWUSR)
    os.environ[name] = value
    return path


def masked(name: str) -> str:
    v = os.environ.get(name, "")
    return f"set, ends ...{v[-4:]}" if len(v) >= 8 else ("set" if v else "not set")


# ------------------------------------------------------------------------------------------------------------- registry
@dataclass(frozen=True)
class Service:
    id: str
    group: str  # model | data
    title: str
    adds: str
    key_env: str = ""  # empty = no key
    signup: str = ""
    steps: tuple = ()
    test_url: str = ""
    auth: str = ""  # header template, {key} substituted; "query:api_key" for query params
    per_second: float = 2.0
    limit_note: str = ""
    remote: bool = False  # sends prompts or queries off the machine with a key
    fallback: tuple = ()  # ordered labels, last one always works
    extra_headers: dict = field(default_factory=dict)


SERVICES = (
    Service(
        "gguf",
        "model",
        "Local model file (GGUF)",
        "Runs the agents on this machine, no egress",
        "SOVCTX_GGUF",
        "https://huggingface.co/Qwen/Qwen2.5-3B-Instruct-GGUF",
        (
            "Download a GGUF (e.g. Qwen2.5-3B-Instruct q4_k_m, Apache-2.0, about 2 GB).",
            "pip install llama-cpp-python",
            "export SOVCTX_GGUF=/path/to/model.gguf",
        ),
        fallback=("local server", "recorded run"),
    ),
    Service(
        "local-server",
        "model",
        "Local server (llama-server, Ollama, LM Studio)",
        "Same, served by an app you already run",
        "",
        "https://docs.ollama.com/api/openai-compatibility",
        (
            "Start one: `ollama serve` then `ollama pull qwen2.5:3b`, or `llama-server -m model.gguf`.",
            "It is found on 127.0.0.1 automatically; pin with SOVCTX_PROVIDER=ollama.",
        ),
        test_url="http://127.0.0.1:11434/api/tags",
        per_second=20,
        fallback=("recorded run",),
    ),
    Service(
        "browser",
        "model",
        "In-browser model (WebGPU)",
        "Runs in the page, nothing leaves the browser",
        "",
        "https://webllm.mlc.ai/docs/user/api_reference.html",
        ("Page only: open the demo page in a WebGPU browser and choose 'In-browser model'.",),
        fallback=("recorded run",),
    ),
    Service(
        "anthropic",
        "model",
        "Anthropic (opt-in)",
        "Claude Haiku drives the agents",
        "ANTHROPIC_API_KEY",
        "https://platform.claude.com/keys/api-keys",
        (
            "Sign in at the console and create a key.",
            "Save it here or export ANTHROPIC_API_KEY.",
            "Allow remote models: export SOVCTX_ALLOW_REMOTE=1 (prompts then go to api.anthropic.com).",
        ),
        test_url="https://api.anthropic.com/v1/models?limit=1",
        auth="x-api-key: {key}",
        per_second=1,
        remote=True,
        extra_headers={"anthropic-version": "2023-06-01"},
        fallback=("local model", "recorded run"),
    ),
    Service(
        "openrouter",
        "model",
        "OpenRouter (opt-in)",
        "Many models through one key; pinned to no-logging, ZDR endpoints",
        "OPENROUTER_API_KEY",
        "https://openrouter.ai/keys",
        (
            "Create a key at openrouter.ai/keys.",
            "Save it here or export OPENROUTER_API_KEY.",
            "export SOVCTX_ALLOW_REMOTE=1",
        ),
        test_url="https://openrouter.ai/api/v1/key",
        auth="Authorization: Bearer {key}",
        per_second=1,
        remote=True,
        limit_note=":free models: 20 req/min, 50/day under 10 credits",
        fallback=("local model", "recorded run"),
    ),
    Service(
        "replay",
        "model",
        "Recorded run",
        "Replays a real two-agent run; always works",
        "",
        "",
        ("Nothing to do: `bash harness/live/demo_live.sh` replays it when no model is set.",),
    ),
    Service(
        "edgar",
        "data",
        "SEC EDGAR",
        "Live filings and XBRL facts",
        "SOVCTX_EDGAR_UA",
        "https://www.sec.gov/os/accessing-edgar-data",
        (
            "No key. SEC requires a User-Agent with your name or company and a contact email.",
            'export SOVCTX_EDGAR_UA="Your Name you@example.com" (yours; not stored anywhere else)',
        ),
        test_url="https://data.sec.gov/submissions/CIK0001239819.json",
        auth="User-Agent: {key}",
        per_second=8,
        limit_note="SEC asks for at most 10 req/s; this uses 8",
        fallback=("cached pack", "recorded sample"),
    ),
    Service(
        "courtlistener",
        "data",
        "CourtListener",
        "Live court opinions",
        "COURTLISTENER_TOKEN",
        "https://www.courtlistener.com/profile/api-token/",
        ("Sign in at courtlistener.com (one account per person).", "Copy the token from Profile > API token."),
        test_url="https://www.courtlistener.com/api/rest/v4/",
        auth="Authorization: Token {key}",
        per_second=5 / 60,
        limit_note="5/min, 50/hour, 125/day per account",
        fallback=("cached pack",),
    ),
    Service(
        "openstates",
        "data",
        "Open States",
        "Live state bills and votes",
        "OPENSTATES_API_KEY",
        "https://open.pluralpolicy.com/accounts/profile/",
        ("Create a free account at open.pluralpolicy.com.", "Copy the API key from your profile."),
        test_url="https://v3.openstates.org/jurisdictions?per_page=1",
        auth="X-API-KEY: {key}",
        per_second=1,
        limit_note="no published limit; 1 req/s",
        fallback=("cached pack",),
    ),
    Service(
        "fred",
        "data",
        "FRED",
        "Macro series for context (not used by the core demo)",
        "FRED_API_KEY",
        "https://fredaccount.stlouisfed.org/apikeys",
        ("Sign in at fredaccount.stlouisfed.org.", "Request an API key (32 characters)."),
        test_url="https://api.stlouisfed.org/fred/series/search?search_text=gdp&limit=1&file_type=json",
        auth="query:api_key",
        per_second=2,
        limit_note="120 req/min",
        fallback=("not needed for the demo",),
    ),
    Service(
        "uspto",
        "data",
        "USPTO Open Data Portal",
        "Patent events (not used by the core demo)",
        "USPTO_API_KEY",
        "https://data.uspto.gov/home",
        ("Sign in at data.uspto.gov and request an API key (identity check required).",),
        per_second=1,
        limit_note="see the portal; header name not verified, so no live test",
        fallback=("not needed for the demo",),
    ),
    Service(
        "packs",
        "data",
        "Cached packs in the store",
        "Every demo query; always works",
        "",
        "",
        ("Nothing to do: the store ships with the public packs.",),
    ),
)
BY_ID = {s.id: s for s in SERVICES}
PACK_COUNTS = {  # real counts from the store stand in for each data API when it has no key
    "edgar": ("MATCH (f:Filing) RETURN count(f) AS n", "filings from the cached SEC packs"),
    "courtlistener": (
        "MATCH (o:Opinion) RETURN count(o) AS n",
        "opinions from the cached law corpus (Caselaw Access Project, CC0)",
    ),
    "openstates": (
        "MATCH (e:Event)-[:AMENDS]->(:Statute) RETURN count(e) AS n",
        "statute amendments from the cached law packs (official state sources, not Open States)",
    ),
    "packs": ("MATCH (n) RETURN count(n) AS n", "nodes in the store"),
}


def _store():
    if os.environ.get("SOVCTX_DB"):
        return os.environ["SOVCTX_DB"]
    try:
        from sovctx import mcp_server

        return str(mcp_server.DEFAULT_DB)
    except Exception:
        return str(HERE.parents[3] / "sovctx" / "store" / "sovctx.rl")


def pack_count(sid, db=None):
    if sid not in PACK_COUNTS:
        return None
    try:
        from sovctx import queries as q
        from sovctx.db import open_store

        with open_store(db or _store()) as c:
            n = q.run(c, PACK_COUNTS[sid][0], {}, 1)["rows"][0]["n"]
        return {"n": n, "what": PACK_COUNTS[sid][1]}
    except Exception as e:  # the store may be absent in a bare checkout: say so, do not fail
        return {"n": None, "what": f"store not readable ({type(e).__name__})"}


# ------------------------------------------------------------------------------------------------------------ status
def _probe_local(url, timeout=0.4):
    try:
        with urllib.request.urlopen(url, timeout=timeout):
            return True
    except Exception:
        return False


def row_status(s: Service, probe=_probe_local) -> dict:
    remote_ok = os.environ.get("SOVCTX_ALLOW_REMOTE") == "1"
    key = bool(s.key_env and os.environ.get(s.key_env))
    if s.id in ("replay", "packs"):
        st = "Ready"
    elif s.id == "gguf":
        st = "Ready" if key and Path(os.environ[s.key_env]).exists() else "Not set up"
    elif s.id == "local-server":
        st = (
            "Ready"
            if any(
                probe(u)
                for u in (
                    "http://127.0.0.1:11434/api/tags",
                    "http://127.0.0.1:9931/v1/models",
                    "http://127.0.0.1:1234/v1/models",
                    "http://127.0.0.1:8080/v1/models",
                )
            )
            else "Not running"
        )
    elif s.id == "browser":
        st = "Page only"
    elif s.remote:
        st = "Needs a key" if not key else ("Ready" if remote_ok else "Key saved, remote off")
    elif s.id == "edgar":
        st = "Ready" if key else "Needs your contact"
    else:
        st = "Ready" if key else "Needs a key"
    active = "live" if st == "Ready" else next(iter(s.fallback), "live")
    return {
        "id": s.id,
        "group": s.group,
        "title": s.title,
        "adds": s.adds,
        "status": st,
        "using": active,
        "key": masked(s.key_env) if s.key_env else "no key needed",
        "key_env": s.key_env or None,
        "limit": s.limit_note or (f"{s.per_second:g} req/s" if s.test_url else ""),
        "signup": s.signup or None,
        "sends_off_machine": s.remote,
    }


WHAT_TO_DO = {
    "Not set up": "optional: point SOVCTX_GGUF at a model file",
    "Not running": "optional: start Ollama or llama-server",
    "Page only": "open the demo page in a WebGPU browser",
    "Needs a key": "optional: setup steps {id}",
    "Key saved, remote off": "to use it: export SOVCTX_ALLOW_REMOTE=1",
    "Needs your contact": 'optional: export SOVCTX_EDGAR_UA="Your Name you@example.com"',
    "Ready": "",
}
FALLBACK_ROW = {"local server": "local-server", "recorded run": "replay", "cached pack": "packs"}


def _resolve(rows):
    """'using' = the first step down the ladder that actually works now, so the screen never names a dead fallback."""
    by = {r["id"]: r for r in rows}
    ready_model = next(
        (r["title"] for r in rows if r["group"] == "model" and r["status"] == "Ready" and r["id"] != "replay"), None
    )
    for r in rows:
        r["todo"] = WHAT_TO_DO.get(r["status"], "").format(id=r["id"])
        if r["using"] == "live":
            continue
        for label in BY_ID[r["id"]].fallback:
            if label == "local model":
                if ready_model:
                    r["using"] = ready_model
                    break
                continue
            rid = FALLBACK_ROW.get(label)
            if rid is None or by.get(rid, {}).get("status") == "Ready":
                r["using"] = by[rid]["title"] if rid else label
                break
        else:
            r["using"] = "Recorded run" if r["group"] == "model" else "Cached packs in the store"
    return rows


def status(probe=_probe_local) -> dict:
    load_keys()
    rows = _resolve([row_status(s, probe) for s in SERVICES])
    models = [r for r in rows if r["group"] == "model"]
    m_active = next((r["title"] for r in models if r["status"] == "Ready" and r["id"] != "replay"), "Recorded run")
    return {
        "headline": "Everything works now with no keys. Add a key only to go live on a source.",
        "next": "bash harness/live/demo_live.sh"
        if m_active == "Recorded run"
        else "python3 harness/live/agents.py --seeds 1",
        "model_in_use": m_active,
        "ladder": {
            "model": ["local file", "local server", "recorded run"],
            "data": ["live API", "keyless public API", "cached pack", "recorded sample"],
        },
        "rows": rows,
        "keys_file": str(KEYS_FILE),
    }


# -------------------------------------------------------------------------------------------------------------- test
def test(sid=None, live=True) -> list[dict]:
    """One cheap check per row. With a key: one live request through the polite limiter. Without: the fallback's real data."""
    load_keys()
    using = {r["id"]: r["using"] for r in status()["rows"]}
    out = []
    for s in SERVICES if sid is None else [BY_ID[sid]]:
        r = {"id": s.id, "title": s.title}
        key = os.environ.get(s.key_env, "") if s.key_env else ""
        can_live = (
            live
            and s.test_url
            and (key or not s.key_env)
            and (not s.remote or os.environ.get("SOVCTX_ALLOW_REMOTE") == "1")
        )
        if s.id == "local-server":
            can_live = live and _probe_local(s.test_url)
        if can_live:
            url, headers = s.test_url, dict(s.extra_headers)
            if s.auth.startswith("query:"):
                url += ("&" if "?" in url else "?") + f"{s.auth[6:]}={key}"
            elif s.auth:
                h, v = s.auth.split(": ", 1)
                headers[h] = v.format(key=key)
            LIMITER.set(urlparse(url).hostname, s.per_second)
            t0 = time.monotonic()
            try:
                code, body = LIMITER.fetch(url, headers)
            except Exception as e:  # network down, DNS, proxy: report and fall back
                code, body = 0, str(e).encode()[:200]
            r.update(
                source="live",
                http=code,
                ms=round((time.monotonic() - t0) * 1000),
                ok=200 <= code < 300,
                sample=_sample(body) if 200 <= code < 300 else None,
            )
            if not r["ok"]:
                r["note"] = (
                    f"live check failed (HTTP {code or 'no connection'}); using {using.get(s.id, 'the cached packs')} instead"
                )
        if not can_live or not r.get("ok"):
            pc = pack_count(s.id)
            if s.id == "replay":
                rec = HERE.parents[2] / "live" / "runs" / "qwen3b-cpu" / "results.md"
                r.update(
                    source="recorded run",
                    ok=rec.exists(),
                    sample=rec.read_text().splitlines()[0] if rec.exists() else None,
                )
            elif pc:
                r.update(source="cached pack", ok=pc["n"] is not None, sample=f"{pc['n']} {pc['what']}")
            elif "source" not in r:
                fb = (
                    "the demo does not need it"
                    if "not needed" in "".join(s.fallback)
                    else f"using {using.get(s.id, 'Recorded run')} instead"
                )
                r.update(source="fallback", ok=True, sample=None, note=f"not set up, so {fb}")
        out.append(r)
    return out


def _sample(body: bytes) -> str:
    try:
        j = json.loads(body)
    except Exception:
        return body[:80].decode(errors="replace")
    if isinstance(j, dict):
        for k in ("name", "entityType", "count", "data", "results", "models", "jurisdictions"):
            if k in j:
                v = j[k]
                return f"{k}: " + (f"{len(v)} items" if isinstance(v, list) else str(v)[:60])
        return "keys: " + ", ".join(list(j)[:5])
    return f"{len(j)} items" if isinstance(j, list) else str(j)[:60]


# ------------------------------------------------------------------------------------------------------- walkthrough
def walkthrough_plan(sid) -> dict:
    s = BY_ID[sid]
    return {
        "open": s.signup,
        "highlight": [
            "button:has-text('Create')",
            "a:has-text('API')",
            "button:has-text('Generate')",
            "a:has-text('Keys')",
        ],
        "never": ["type into fields", "submit forms", "read page content"],
        "then": f"setup set {sid}",
    }


def walkthrough(sid) -> dict:
    """Open the official page in a visible browser and outline likely key buttons. The person does every click and entry."""
    plan = walkthrough_plan(sid)
    if not plan["open"]:
        return {**plan, "ran": False, "why": "no signup page for this row"}
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return {
            **plan,
            "ran": False,
            "why": "Playwright not installed (pip install playwright && playwright install chromium); open the link instead",
        }
    if not os.environ.get("DISPLAY") and sys.platform.startswith("linux"):
        return {**plan, "ran": False, "why": "no display here; open the link on your computer"}
    with sync_playwright() as p:
        b = p.chromium.launch(headless=False)
        pg = b.new_page()
        pg.goto(plan["open"])
        for sel in plan["highlight"]:
            try:
                pg.locator(sel).first.evaluate(
                    "e => { e.style.outline = '3px solid #f5a623'; e.scrollIntoView({block: 'center'}); }", timeout=1500
                )
            except Exception:
                pass
        pg.wait_for_event("close", timeout=0)
        b.close()
    return {**plan, "ran": True}


# ----------------------------------------------------------------------------------------------------------------- CLI
def _print_status(st):
    print(st["headline"])
    print(f"Model in use: {st['model_in_use']}.  Next: {st['next']}\n")
    for g in ("model", "data"):
        print("Models" if g == "model" else "Data sources")
        for r in (x for x in st["rows"] if x["group"] == g):
            using = "" if r["using"] == "live" else f"  now using: {r['using']}"
            print(f"  {r['title']:<46} {r['status']:<22}{using}")
            if r["todo"]:
                print(f"  {'':<46} {r['todo']}")
        print()
    print(f"Keys you save go to {st['keys_file']} (only you can read it; never in the project).")
    print("Check everything works: python3 -m sovharness.setup test")


def main(argv=None):
    import argparse

    ap = argparse.ArgumentParser(prog="sovctx setup", description=__doc__.split("\n\n")[0])
    ap.add_argument("cmd", nargs="?", default="status", choices=["status", "test", "steps", "set", "walkthrough"])
    ap.add_argument("id", nargs="?")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--offline", action="store_true", help="test without network: fallbacks only")
    a = ap.parse_args(argv)
    if a.cmd in ("steps", "set", "walkthrough") and a.id not in BY_ID:
        ap.error(f"give one of: {', '.join(BY_ID)}")
    if a.cmd == "status":
        st = status()
        print(json.dumps(st, indent=1)) if a.json else _print_status(st)
    elif a.cmd == "test":
        res = test(a.id, live=not a.offline)
        if a.json:
            print(json.dumps(res, indent=1))
        else:
            for r in res:
                mark = "OK  " if r.get("ok") else "FAIL"
                print(
                    f"{mark} {r['title']:<46} from {r['source']}: {r.get('sample') or ''} {r.get('note', '')}".rstrip()
                )
    elif a.cmd == "steps":
        s = BY_ID[a.id]
        out = {
            "id": s.id,
            "title": s.title,
            "signup": s.signup,
            "steps": list(s.steps),
            "key_env": s.key_env,
            "limit": s.limit_note,
            "sends_off_machine": s.remote,
        }
        print(json.dumps(out, indent=1)) if a.json else print(
            "\n".join([s.title, s.signup or "", *[f"{i}. {x}" for i, x in enumerate(s.steps, 1)], s.limit_note]).strip()
        )
    elif a.cmd == "set":
        s = BY_ID[a.id]
        if not s.key_env:
            print(f"{s.title} needs no key.")
            return 0
        v = getpass.getpass(f"{s.key_env} (input hidden): ").strip()
        if not v:
            print("nothing saved")
            return 1
        p = save_key(s.key_env, v)
        print(f"saved to {p} ({masked(s.key_env)}). Test: setup test {s.id}")
    elif a.cmd == "walkthrough":
        print(json.dumps(walkthrough(a.id), indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
