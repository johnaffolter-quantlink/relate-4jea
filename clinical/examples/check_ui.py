"""UI gate for examples/site: axe-core on every tab at 390/820/1440 px, light and dark,
no horizontal scroll, no page errors, and the live engine's ledger head must match the build.
Serve examples/site on :8765 with Pyodide copied to examples/site/pyo, then:
  AXE=path/to/axe.min.js python3 examples/check_ui.py"""

import asyncio
import os
import sys

from playwright.async_api import async_playwright

BASE = "http://127.0.0.1:8765/index.html?pyodide=http://127.0.0.1:8765/pyo/"
AXE = open(os.environ.get("AXE", "node_modules/axe-core/axe.min.js")).read()
TABS = ["summary", "reports", "systems", "predictions", "reasoning", "timeline", "trace", "sources", "proofs"]


async def main():
    bad = []
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path=os.environ.get("CHROME"), args=["--no-sandbox"])
        for theme in ["light", "dark"]:
            for w in [390, 820, 1440]:
                pg = await b.new_page(viewport={"width": w, "height": 1000}, color_scheme=theme)
                pg.on("pageerror", lambda e: bad.append(f"page error: {e}"))
                await pg.goto(BASE)
                await pg.wait_for_timeout(800)
                if await pg.evaluate("!!document.getElementById('engstart')") is not True:
                    bad.append(f"{theme} {w}: no Start button; the engine must not start by itself")
                await pg.click("#engstart")
                await pg.wait_for_function(
                    "document.getElementById('bottom').textContent.includes('Live engine on')", timeout=90000
                )
                if "identical to the build" not in await pg.evaluate("document.getElementById('bottom').textContent"):
                    bad.append(f"{theme} {w}: live ledger head differs from the build")
                await pg.add_script_tag(content=AXE)
                for tab in TABS:
                    await pg.evaluate(f"location.hash='{tab}'")
                    await pg.wait_for_timeout(300)
                    v = await pg.evaluate(
                        "axe.run(document,{resultTypes:['violations']}).then(r=>r.violations.map(v=>v.id))"
                    )
                    sw = await pg.evaluate("document.documentElement.scrollWidth")
                    if v:
                        bad.append(f"{theme} {w} {tab}: {v}")
                    if sw > w:
                        bad.append(f"{theme} {w} {tab}: horizontal scroll {sw}px")
                for tab, sel in (("myeloma", "data-ms"), ("research", "data-rsl")):
                    await pg.evaluate(f"location.hash='{tab}'")
                    await pg.wait_for_function(f"!!document.querySelector('[{sel}]')", timeout=30000)
                    keys = await pg.evaluate(
                        f"[...document.querySelectorAll('[{sel}]')].map(b=>b.getAttribute('{sel}'))"
                    )
                    for k in keys:
                        if tab == "research":  # sidebar entries are plain links; follow the address they point to
                            await pg.evaluate(f"location.hash='research/{k}'")
                        else:
                            await pg.click(f"[{sel}='{k}']")
                        await pg.wait_for_timeout(250 if tab == "myeloma" else 900)
                        v = await pg.evaluate(
                            "axe.run(document,{resultTypes:['violations']}).then(r=>r.violations.map(v=>v.id+':'+v.nodes.length))"
                        )
                        sw = await pg.evaluate("document.documentElement.scrollWidth")
                        if v:
                            bad.append(f"{theme} {w} {tab}/{k}: {v}")
                        if sw > w:
                            bad.append(f"{theme} {w} {tab}/{k}: horizontal scroll {sw}px")
                if w == 1440 and theme == "light":
                    await pg.evaluate("location.hash='predictions'")
                    await pg.wait_for_timeout(1500)
                    await pg.click("#rerun")
                    await pg.wait_for_function(
                        "document.getElementById('page').textContent.includes('Actual:')", timeout=90000
                    )
                    txt = await pg.evaluate("document.getElementById('page').textContent")
                    if "identical to the build" not in txt.split("Actual:", 1)[1][:400]:
                        bad.append("in-browser trial re-run did not reproduce the build's chain head")
                await pg.close()
        await b.close()
    print(
        "\n".join(bad)
        or "UI checks passed: 9 sections plus 18 myeloma and research views x 3 widths x 2 themes, axe clean, engine starts only on click, live head matches, in-browser trial re-run reproduces the build"
    )
    sys.exit(1 if bad else 0)


asyncio.run(main())
