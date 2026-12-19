// UX-law checks on the offline page (needs Playwright and Chrome): node tools/ui_check.js [path-to-standalone.html]
// Hick: at most 7 nav items. One primary action: at most 1 visible .cta per view.
// Fitts: buttons at least 28 px tall with a mouse, and 44 px on a coarse pointer, which is
// what docs/UX.md promises. Also: no horizontal scroll, no text under 11 px, no page errors.
// Exit 1 on any failure.
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const path = require('path');
const file = 'file://' + path.resolve(process.argv[2] || path.join(__dirname, '..', 'explorer', 'standalone.html'));
const TABS = ['Ask', 'Canvas', 'Review'];
(async () => {
  const b = await chromium.launch({ executablePath: process.env.CHROME, args: ['--no-sandbox'] });
  let fails = 0;
  const fail = (ok, msg) => { if (!ok) { fails++; console.log('FAIL', msg); } };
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
    check(errs.length === 0, 'page errors: ' + errs.slice(0, 2).join(' | '));
    await p.close();
  }

  // Fitts on a finger. docs/UX.md promises 44 px targets on a coarse pointer, and the
  // page delivers it through --h-control, which the coarse media query raises. A
  // component that hardcodes its own height silently defeats that, which is exactly
  // how the canvas rail lost it, so the promise is measured on a touch viewport
  // rather than assumed from the stylesheet.
  {
    const p = await b.newPage({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });
    await p.addInitScript(() => localStorage.setItem('sovctx-notice-v1', '1'));
    await p.goto(file);
    await p.waitForSelector('html[data-ready=true]', { timeout: 120000 });
    for (const t of TABS) {
      await p.click('#nav-toggle');
      await p.click(`#nav .tab[aria-label="${t}"]`);
      await p.waitForTimeout(1500);
      const r = await p.evaluate(() => {
        const want = parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--h-control')) || 44;
        const vis = (e) => { const b = e.getBoundingClientRect(); return b.width > 0 && b.height > 0 && b.top < innerHeight && getComputedStyle(e).visibility !== 'hidden'; };
        const small = [...document.querySelectorAll('main button:not(.lnk), main select, #nav button')]
          .filter(vis).filter((e) => e.getBoundingClientRect().height < want - 0.5)
          .map((e) => `${e.className || e.id}@${Math.round(e.getBoundingClientRect().height)}`);
        return { want, small: [...new Set(small)] };
      });
      fail(r.want >= 44, `coarse pointer: --h-control is ${r.want} px, under the 44 px promised in docs/UX.md`);
      fail(r.small.length === 0, `${t} on a coarse pointer: ${r.small.length} controls under ${r.want} px (${r.small.slice(0, 4).join(', ')})`);
    }
    await p.close();
  }
  await b.close();
  console.log(fails ? `${fails} failures` : 'ui_check: all passed');
  process.exit(fails ? 1 : 0);
})();
