// Spacing and target-size check of the Builder, at desktop (1440) and phone (390) width, against explorer/standalone.html.
//   node tools/builder_spacing_check.js [path-to-standalone.html]
// Rules: spacing on the 4 px grid; controls at least 32 px high (44 on touch); no text under 12 px.
// Why: Fitts (target size), proximity (a few gap sizes say what belongs together), legibility. It fails with the element named.
const assert = require('node:assert/strict');
const path = require('node:path');
const { chromium } = require('playwright');

(async () => {
  const file = path.resolve(process.argv[2] || path.join(__dirname, '..', 'explorer', 'standalone.html'));
  const browser = await chromium.launch();
  for (const [w, h] of [[1440, 900], [390, 844]]) {
    const p = await (await browser.newContext({ viewport: { width: w, height: h }, hasTouch: w < 500 })).newPage();
    await p.goto('file://' + file);
    await p.waitForFunction(() => document.documentElement.dataset.ready === 'true', null, { timeout: 120000 });
    await p.evaluate(() => { localStorage.clear(); location.hash = '#builder' });
    await p.waitForSelector('.bd-b');
    const got = p.getByRole('button', { name: 'Got it' }); if (await got.isVisible().catch(() => false)) await got.click();
    await p.waitForTimeout(400);
    await p.locator('.bd-b').nth(2).click({ position: { x: 20, y: 30 } }).catch(() => {});
    const r = await p.evaluate((width) => {
      const ok = new Set([0, 1, 2, 4, 8, 12, 16, 24, 32, 48]), off = new Set(), small = new Set(), tiny = new Set()
      const name = (e) => (e.id ? '#' + e.id : '') + '.' + String(e.className).split(' ').slice(0, 2).join('.') + ' "' + (e.getAttribute('aria-label') || e.textContent || '').trim().slice(0, 18) + '"'
      document.querySelectorAll('.bd, .bd *').forEach((e) => {
        const r = e.getBoundingClientRect(); if (!r.width || !r.height || e.closest('.bd-body') || e.closest('svg')) return
        const f = getComputedStyle(e)
        ;['paddingTop', 'paddingRight', 'paddingBottom', 'paddingLeft', 'marginTop', 'marginBottom', 'marginLeft', 'marginRight', 'rowGap', 'columnGap'].forEach((k) => {
          if (f[k] === 'auto' || e.classList.contains('bd-hint2')) return
          const v = parseFloat(f[k]); if (v && !ok.has(Math.round(v * 10) / 10)) off.add(name(e) + ' ' + k + '=' + f[k])
        })
        if (e.matches('button,select,input:not([type=range]),textarea,summary,a,[role=tab]')) {
          const min = width < 500 ? 44 : 32
          if (r.height < min - 0.5 || (r.width < min - 0.5 && !e.matches('select,input,textarea,.chip'))) small.add(name(e) + ' ' + Math.round(r.width) + 'x' + Math.round(r.height))
        }
        if (parseFloat(f.fontSize) < 12 && [...e.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim())) tiny.add(name(e) + ' ' + f.fontSize)
      })
      return { off: [...off], small: [...small], tiny: [...tiny] }
    }, w)
    assert.deepEqual(r.off, [], w + 'px: off-grid spacing');
    assert.deepEqual(r.small, [], w + 'px: targets too small');
    assert.deepEqual(r.tiny, [], w + 'px: text under 12px')
    console.log('ok  ' + w + 'px: spacing on the grid, targets large enough, text legible')
    await p.context().close()
  }
  await browser.close(); console.log('builder_spacing_check: all passed')
})().catch((e) => { console.error(e.message); process.exit(1) })
