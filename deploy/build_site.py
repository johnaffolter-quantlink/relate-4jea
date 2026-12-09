#!/usr/bin/env python3
"""Build the static site into dist/: the offline explorer page plus the deploy wizard. Standard library only.

Run: python3 deploy/build_site.py [--out dist]
dist/index.html          explorer/standalone.html (store and WASM engine are inside the file)
dist/deploy/index.html   deploy/wizard.html
dist/_headers            security headers for Cloudflare
dist/404.html            plain not-found page
dist/version.txt         what was built, with a hash of the page
Refuses to build if a credential or store file would land in dist/.
"""

from __future__ import annotations

import argparse
import hashlib
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "explorer" / "standalone.html"
WIZARD = ROOT / "deploy" / "wizard.html"
LIMIT = 25 * 1024 * 1024  # Cloudflare's per-file limit; the smallest of the three hosts
FORBIDDEN = (".auth-token", ".rl", ".env", ".pem", ".key")
HEADERS = """/*
  X-Content-Type-Options: nosniff
  Referrer-Policy: no-referrer
  X-Frame-Options: SAMEORIGIN
  Cache-Control: public, max-age=0, must-revalidate
"""
NOT_FOUND = (
    "<!doctype html><meta charset=utf-8><title>Not found</title><p>Not found. <a href=/>Open the explorer</a>.</p>\n"
)


def build(out: Path) -> dict:
    if not PAGE.is_file():
        raise SystemExit(f"missing {PAGE}: build the page first (make page)")
    size = PAGE.stat().st_size
    if size > LIMIT:
        raise SystemExit(f"page is {size} bytes, over the {LIMIT} byte per-file limit of Cloudflare")
    if out.exists():
        shutil.rmtree(out)
    (out / "deploy").mkdir(parents=True)
    shutil.copyfile(PAGE, out / "index.html")
    if WIZARD.is_file():
        shutil.copyfile(WIZARD, out / "deploy" / "index.html")
    (out / "_headers").write_text(HEADERS)
    (out / "404.html").write_text(NOT_FOUND)
    digest = hashlib.sha256(PAGE.read_bytes()).hexdigest()
    (out / "version.txt").write_text(f"sovctx explorer\nrelate-db 1.6.0 (pinned)\npage sha256 {digest}\nbytes {size}\n")
    bad = [p for p in out.rglob("*") if p.is_file() and p.name.endswith(FORBIDDEN)]
    if bad:
        shutil.rmtree(out)
        raise SystemExit(f"refusing to publish: {[str(b) for b in bad]}")
    return {
        "out": str(out),
        "files": sorted(str(p.relative_to(out)) for p in out.rglob("*") if p.is_file()),
        "page_bytes": size,
        "sha256": digest,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "dist"))
    a = ap.parse_args(argv)
    r = build(Path(a.out))
    print(f"built {r['out']}: {', '.join(r['files'])}; page {r['page_bytes'] / 1e6:.1f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
