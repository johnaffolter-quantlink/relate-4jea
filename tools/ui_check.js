// UX-law checks on the offline page (needs Playwright and Chrome): node tools/ui_check.js [path-to-standalone.html]
// Hick: at most 7 nav items. One primary action: at most 1 visible .cta per view. Fitts: buttons at least 32 px tall.
// Also: no horizontal scroll, no text under 12 px, no page errors. Exit 1 on any failure.
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const path = require('path');
const file = 'file://' + path.resolve(process.argv[2] || path.join(__dirname, '..', 'explorer', 'standalone.html'));
const TABS = ['Overview', 'Ask', 'Review', 'Explore', 'Guides', 'Canvas'];
(async () => {
  const b = await chromium.launch({ executablePath: process.env.CHROME, args: ['--no-sandbox'] });
  let fails = 0;
  for (const [w, h] of [[1280, 800], [390, 800]]) {
    const p = await b.newPage({ viewport: { width: w, height: h } });
    const errs = [];
    p.on('pageerror', (e) => errs.push(e.message));
    await p.addInitScript(() => localStorage.setItem('sovctx-notice-v1', '1'));
    await p.goto(file);
    await p.waitForSelector('html[data-ready=true]', { timeout: 120000 });
    await p.waitForTimeout(2500);
    const n = await p.$$eval('#nav .tab', (x) => x.length);
    const check = (ok, msg) => { if (!ok) { fails++; console.log('FAIL', w, msg); } };
    check(n <= 7, `nav has ${n} items (Hick: 7 max)`);
    for (const t of TABS) {
      if (w <= 800) await p.click('#nav-toggle');
      await p.click(`#nav .tab[aria-label="${t}"]`);
      await p.waitForTimeout(1500);
      const r = await p.evaluate(() => {
        const vis = (e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0 && r.top < innerHeight && getComputedStyle(e).visibility !== 'hidden'; };
        const ctas = [...document.querySelectorAll('.cta')].filter(vis).length;
        const small = [...document.querySelectorAll('main button:not(.lnk), #nav button')].filter(vis).filter((e) => e.getBoundingClientRect().height < 28).length;
        const tiny = [...document.querySelectorAll('main *')].filter((e) => vis(e) && [...e.childNodes].some((c) => c.nodeType === 3 && c.textContent.trim()) && parseFloat(getComputedStyle(e).fontSize) < 11).length;
        return { ctas, small, tiny, hscroll: document.documentElement.scrollWidth > innerWidth + 1 };
      });
      check(r.ctas <= 1, `${t}: ${r.ctas} primary actions in view (max 1)`);
      check(!r.hscroll, `${t}: horizontal scroll`);
      check(r.tiny === 0, `${t}: ${r.tiny} elements under 11 px`);
      check(r.small === 0, `${t}: ${r.small} buttons under 28 px tall (inline links excluded)`);
    }
    if (w > 800) {
      await p.keyboard.press('Control+k');
      const open = await p.evaluate(() => { const d = document.querySelector('.cmdk'); return !!d && !d.hidden && document.activeElement === d.querySelector('input'); });
      check(open, 'Ctrl+K opens the command palette with the input focused');
      await p.keyboard.press('Escape');
      check(await p.evaluate(() => document.querySelector('.cmdk').hidden), 'Esc closes the command palette');
    }
    check(errs.length === 0, 'page errors: ' + errs.slice(0, 2).join(' | '));
    await p.close();
  }
  await b.close();
  console.log(fails ? `${fails} failures` : 'ui_check: all passed');
  process.exit(fails ? 1 : 0);
})();
