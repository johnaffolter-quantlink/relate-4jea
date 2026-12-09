"""Probe the built page the way a person would, with headless Chrome: navigation, call to action, disclaimer, layout, console.

    python3 -I ui_probe.py [PAGE.html] [--json OUT]

Checks per view at 1280x800 and 390x844 (rubric rows 3, 4, 5, 7; see research/page-rubric.md):
  N1 reachable: every nav item opens its view in one click and the deep link #<view> opens the same view
  C1 one call to action: exactly one visible .cta (the page's primary action) without scrolling
  D1 disclaimer: views in law, finance or health show the matching notice text on screen
  L1 layout: no horizontal scroll, no element wider than the viewport, text not clipped under 12 px
  E1 errors: no console errors or failed requests
Exit 1 on any failure. Results are plain rows: view, size, check, pass or fail, note.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

PAGE = next(
    (a for a in sys.argv[1:] if a.endswith(".html")),
    str(Path(__file__).resolve().parents[1] / "explorer/standalone.html"),
)
SIZES = {"desktop": (1280, 800), "phone": (390, 844)}
NOTICE = {"law": r"not legal advice", "finance": r"not financial or tax advice", "health": r"not medical advice"}
JS_FOLD = """() => {
  const vh = innerHeight, vw = innerWidth;
  const vis = e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none' && r.top < vh && r.bottom > 0; };
  const prim = [...document.querySelectorAll('#main .cta')].filter(vis);  // the page marks its one primary action with .cta
  const wide = [...document.querySelectorAll('#main *')].filter(e => { const r = e.getBoundingClientRect(); return r.width > vw + 1 && vis(e); })
    .slice(0, 3).map(e => e.tagName + '.' + e.className);
  const small = [...document.querySelectorAll('#main p, #main li, #main td, #main button')]
    .filter(e => vis(e) && e.textContent.trim().length > 3 && parseFloat(getComputedStyle(e).fontSize) < 12).length;
  return {cta: prim.map(e => (e.textContent || '').trim().slice(0, 40)), hscroll: document.documentElement.scrollWidth > vw + 1,
          wide, small, text: document.body.innerText.slice(0, 20000), h1: ([...document.querySelectorAll('#main h1, #main h2')].find(vis) || {}).textContent || ''};
}"""


def run() -> list[tuple]:
    rows: list[tuple] = []
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
        for size, (w, h) in SIZES.items():
            ctx = b.new_context(viewport={"width": w, "height": h})
            pg = ctx.new_page()
            errs: list[str] = []
            pg.on("console", lambda m, errs=errs: errs.append(m.text[:100]) if m.type == "error" else None)
            pg.on("requestfailed", lambda r, errs=errs: errs.append("request failed " + r.url[:80]))
            pg.goto("file://" + PAGE if not PAGE.startswith("http") else PAGE)
            pg.wait_for_selector("#nav a, #nav button", timeout=120000)
            pg.wait_for_timeout(8000)  # the wasm engine loads in the background; #boot is not removed by the page
            items = pg.eval_on_selector_all(
                "#nav a, #nav button",
                "els => els.map(e => ({t: e.textContent.trim(), h: e.getAttribute('href') || '', id: e.id || ''}))",
            )
            rows.append(
                ("nav", size, "N0 nav items", bool(items), f"{len(items)}: " + ", ".join(i["t"] for i in items))
            )
            for i, it in enumerate(items):
                name = it["t"] or f"item{i}"
                pg.locator("#nav a, #nav button").nth(i).click()
                pg.wait_for_timeout(700)
                hash_after = pg.evaluate("location.hash")
                m = pg.evaluate(JS_FOLD)
                rows.append(
                    (
                        name,
                        size,
                        "N1 opens in one click",
                        bool(m["h1"].strip() or m["text"].strip()),
                        f"hash={hash_after!r} title={m['h1'].strip()[:40]!r}",
                    )
                )
                if hash_after:
                    pg.goto(pg.url.split("#")[0] + hash_after)
                    pg.wait_for_timeout(500)
                    again = pg.evaluate(JS_FOLD)
                    rows.append((name, size, "N2 deep link opens same view", again["h1"] == m["h1"], hash_after))
                else:
                    rows.append((name, size, "N2 deep link opens same view", False, "no hash after click"))
                n = len(m["cta"])
                rows.append((name, size, "C1 one call to action above the fold", n == 1, f"{n}: {m['cta'][:3]}"))
                low = m["text"].lower()
                dom = next(
                    (d for d in NOTICE if re.search(rf"\b{d}\b", low) or re.search(rf"\b{d}\b", name.lower())), None
                )
                if dom:
                    rows.append((name, size, "D1 disclaimer shown", bool(re.search(NOTICE[dom], low)), NOTICE[dom]))
                rows.append(
                    (
                        name,
                        size,
                        "L1 no horizontal scroll or overflow",
                        not m["hscroll"] and not m["wide"],
                        f"hscroll={m['hscroll']} wide={m['wide']}",
                    )
                )
                rows.append((name, size, "L2 text at least 12 px", m["small"] == 0, f"{m['small']} small elements"))
            rows.append(("page", size, "E1 no console errors", not errs, "; ".join(errs[:3])))
            ctx.close()
        b.close()
    return rows


def main() -> int:
    rows = run()
    bad = [r for r in rows if not r[3]]
    for v, s, c, ok, note in rows:
        print(f"{'PASS' if ok else 'FAIL'} {s:7} {v:14} {c}  {note}")
    print(f"\n{len(rows) - len(bad)} pass, {len(bad)} fail")
    if "--json" in sys.argv:
        Path(sys.argv[sys.argv.index("--json") + 1]).write_text(json.dumps(rows, indent=1))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
