"""`sovctx deploy --target vercel|cloudflare|aws`: check what you have, then print the steps. It never deploys anything itself.

The page is static and read-only (store and engine are inside explorer/standalone.html), so no server, key or account setting is needed
beyond your own login on the host.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REPO = "https://github.com/johnaffolter-quantlink/relate-4jea"
TARGETS = ("vercel", "cloudflare", "aws")

STEPS = {
    "vercel": [
        f"Easiest: open https://vercel.com/new/clone?repository-url={REPO} and sign in to YOUR Vercel account.",
        "Or from a terminal: npx vercel login, then npx vercel deploy --prod (vercel.json sets the build).",
    ],
    "cloudflare": [
        f"Easiest: open https://deploy.workers.cloudflare.com/?url={REPO} and pick YOUR personal account.",
        "Or from a terminal: npx wrangler login, then npx wrangler deploy (wrangler.toml sets the build).",
        "Do not use a company account unless it is yours to use.",
    ],
    "aws": [
        "Run deploy/aws/deploy.sh. It shows the account number and asks before changing anything.",
        "It creates a private S3 bucket and a CloudFront address with HTTPS. Delete later with: aws cloudformation delete-stack --stack-name sovctx-explorer (empty the bucket first).",
    ],
}
NEEDS = {"vercel": ["node", "npx"], "cloudflare": ["node", "npx"], "aws": ["aws", "gzip"]}


def _which(name: str) -> bool:
    return shutil.which(name) is not None


def check(target: str, root: Path = ROOT, build: bool = False) -> dict:
    if target not in TARGETS:
        raise ValueError(f"target must be one of {', '.join(TARGETS)}")
    items = []

    def add(ok: bool, what: str, fix: str = ""):
        items.append({"ok": bool(ok), "what": what, "fix": "" if ok else fix})

    add(sys.version_info >= (3, 9), "Python 3.9 or newer", "install Python 3.9+")
    page = root / "explorer" / "standalone.html"
    add(page.is_file(), "explorer/standalone.html exists", "run `make page` to build it")
    if page.is_file():
        add(
            page.stat().st_size < 25 * 1024 * 1024,
            f"page is {page.stat().st_size / 1e6:.1f} MB (Cloudflare limit 25 MB)",
            "the page grew past the host limit",
        )
    add((root / "deploy" / "build_site.py").is_file(), "deploy/build_site.py exists", "restore deploy/ from the repo")
    for tool in NEEDS[target]:
        add(
            _which(tool),
            f"`{tool}` is installed",
            f"install {tool}; or use the one-click link below and skip the terminal",
        )
    if build and page.is_file():
        r = subprocess.run([sys.executable, str(root / "deploy" / "build_site.py")], capture_output=True, text=True)
        add(r.returncode == 0, "static build works", r.stderr.strip() or r.stdout.strip())
    return {
        "target": target,
        "ready": all(i["ok"] for i in items),
        "checks": items,
        "steps": STEPS[target],
        "writes": "nothing; this command only checks and prints",
    }


def render(res: dict) -> str:
    out = [f"Deploy target: {res['target']}", ""]
    for i in res["checks"]:
        out.append(f"  [{'ok' if i['ok'] else '!!'}] {i['what']}" + (f"  -> {i['fix']}" if i["fix"] else ""))
    out += ["", "Steps:"] + [f"  {n}. {s}" for n, s in enumerate(res["steps"], 1)]
    out += ["", "Nothing was deployed. The site is read-only: no keys, no server."]
    return "\n".join(out)
