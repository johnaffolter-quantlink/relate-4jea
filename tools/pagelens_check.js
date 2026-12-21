// Local PageLens-style layout check plus UX-law detectors on the offline page. No network, no hosted model.
//   node tools/pagelens_check.js [path-to-standalone.html]
// Layout measures (overflow, tap targets, as-of text) copy the logic of quantlink-main's tools/pr-proof capture and use its thresholds
// (tap target 24 px, three clipped texts is major, more than 20% small is "many small"); the picks are printed, not turned into a score,
// because the real rubric lives in that repo. Detectors, each tied to a law:
//   Fitts      visible controls at least 24 px in both directions (canvas cards scale with zoom and are exempt), and a target under 24 px at least 4 px from its neighbour
//   WCAG 1.4.3 text contrast at least 4.5:1 (3:1 for 18 px+ or bold 14 px+) against the nearest opaque background
//   Miller     no group of more than 9 sibling controls without a heading or role=group around it
//   Doherty    a tab switch settles within 400 ms
//   Hick       at most 7 nav items; Von Restorff: at most one .cta visible per view
//   Jakob      buttons with the same label have the same height everywhere on the view
// Exit 1 on any failure.
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const path = require('path');
const file = 'file://' + path.resolve(process.argv[2] || path.join(__dirname, '..', 'explorer', 'standalone.html'));
const TABS = ['Ask', 'Canvas', 'Review'];
const SEL = 'a[href],button,input,select,textarea,[role=button],[role=tab],[role=menuitem]';

const measure = ({ sel }) => {
  const vis = (e) => { const s = getComputedStyle(e), r = e.getBoundingClientRect(); return s.visibility !== 'hidden' && s.display !== 'none' && r.width > 0 && r.height > 0 && r.bottom > 0 && r.right > 0 && r.top < innerHeight && r.left < innerWidth }
  const ctl = [...document.querySelectorAll(sel)].filter(vis)
  // WCAG 2.5.8 exempts a link inside a line of text: its size follows the text around it
  const inText = (e) => e.tagName === 'A' && getComputedStyle(e).display === 'inline' && [...e.parentElement.childNodes].some((n) => n !== e && n.textContent.trim())
  const small = ctl.filter((e) => !e.closest('.cv-card') && !inText(e)).filter((e) => { const r = e.getBoundingClientRect(); return r.width < 24 || r.height < 24 })
  const clipped = [...document.querySelectorAll('body *')].filter((e) => vis(e) && e.clientWidth > 1 && e.scrollWidth > e.clientWidth + 2 && ['hidden', 'clip'].includes(getComputedStyle(e).overflowX) && e.children.length === 0 && e.textContent.trim().length > 0 && getComputedStyle(e).textOverflow !== 'ellipsis').length
  const txt = document.body.innerText
  const rgb = (c) => { const m = c.match(/[\d.]+/g); return m ? m.map(Number) : [0, 0, 0, 1] }
  const lum = ([r, g, b]) => { const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4) }; return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b) }
  const bgOf = (e) => { for (let n = e; n; n = n.parentElement) { const c = rgb(getComputedStyle(n).backgroundColor); if (c.length < 4 || c[3] >= 0.99) return c } return [255, 255, 255] }
  const low = []
  for (const e of document.querySelectorAll('body *')) {
    if (!vis(e) || ![...e.childNodes].some((c) => c.nodeType === 3 && c.textContent.trim())) continue
    const s = getComputedStyle(e), fg = rgb(s.color), bg = bgOf(e), a = fg[3] == null ? 1 : fg[3]
    const mix = fg.slice(0, 3).map((v, i) => v * a + bg[i] * (1 - a))
    const L1 = lum(mix), L2 = lum(bg), ratio = (Math.max(L1, L2) + 0.05) / (Math.min(L1, L2) + 0.05)
    const big = parseFloat(s.fontSize) >= 24 || (parseFloat(s.fontSize) >= 18.66 && Number(s.fontWeight) >= 700)
    if (ratio < (big ? 3 : 4.5)) low.push((e.className || e.tagName) + ' ' + ratio.toFixed(2))
  }
  const tight = []
  const boxes = ctl.map((e) => e.getBoundingClientRect())
  for (let i = 0; i < boxes.length; i++) for (let j = i + 1; j < boxes.length; j++) {
    const a = boxes[i], b = boxes[j]
    const dx = Math.max(a.left - b.right, b.left - a.right), dy = Math.max(a.top - b.bottom, b.top - a.bottom)
    if (dx < 0 && dy < 0) continue // nested or overlapping controls are one target
    if (Math.min(a.width, a.height) >= 24 && Math.min(b.width, b.height) >= 24) continue // WCAG 2.5.8: spacing only matters for undersized targets
    if (Math.max(dx, dy) >= 0 && Math.max(dx, dy) < 4 && Math.min(dx, dy) < 0) tight.push(i + ':' + j)
  }
  const big = []
  for (const p of document.querySelectorAll('main *, #nav')) {
    const kids = [...p.children].filter((c) => vis(c) && c.matches(sel) && !c.classList.contains('cv-card')) // canvas cards are the data, not a menu
    if (kids.length > 9 && !p.closest('[role=toolbar],[role=group],fieldset,[role=listbox],[role=grid]') && !(p.previousElementSibling && /^H[1-6]$/.test(p.previousElementSibling.tagName))) big.push((p.className || p.tagName) + ' ' + kids.length)
  }
  const byLabel = {}
  ctl.filter((e) => e.tagName === 'BUTTON' && e.textContent.trim().length > 1 && !e.closest('#nav')).forEach((e) => { (byLabel[e.textContent.trim()] ||= new Set()).add(Math.round(e.getBoundingClientRect().height)) })
  const jakob = Object.entries(byLabel).filter(([, s]) => s.size > 1).map(([k, s]) => k + ' ' + [...s].join('/'))
  return { hscroll: document.documentElement.scrollWidth > innerWidth + 1, controls: ctl.length, small: small.map((e) => (e.id || e.className || e.tagName) + ''), clipped, asof: /as of|updated|last (run|updated)|\b20\d\d-\d\d-\d\d\b/i.test(txt), low: low.slice(0, 6), lowN: low.length, tight: tight.length, big, jakob, ctas: [...document.querySelectorAll('.cta')].filter(vis).length, nav: document.querySelectorAll('#nav .tab').length }
}

;(async () => {
  const b = await chromium.launch({ executablePath: process.env.CHROME, args: ['--no-sandbox'] })
  let fails = 0
  for (const [w, h] of [[1440, 900], [390, 844]]) {
    const p = await b.newPage({ viewport: { width: w, height: h }, hasTouch: w < 800 })
    const errs = []
    p.on('pageerror', (e) => errs.push(e.message))
    await p.addInitScript(() => localStorage.setItem('sovctx-notice-v1', '1'))
    await p.goto(file)
    await p.waitForSelector('html[data-ready=true]', { timeout: 120000 })
    await p.waitForTimeout(1500)
    for (const t of TABS) {
      if (w <= 800) await p.click('#nav-toggle')
      const t0 = Date.now()
      await p.click(`#nav .tab[aria-label="${t}"]`)
      await p.waitForFunction(() => document.readyState === 'complete')
      await p.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))))
      const ms = Date.now() - t0
      await p.waitForTimeout(800)
      const m = await p.evaluate(measure, { sel: SEL })
      const picks = { overflow: m.hscroll || m.clipped >= 3 ? 'major' : m.clipped > 0 ? 'minor' : 'none', tap_targets: m.small.length === 0 ? 'all_ok' : m.small.length / Math.max(m.controls, 1) > 0.2 ? 'many_small' : 'some_small', data_freshness: m.asof ? 'shown_current' : 'not_shown' }
      console.log(`${w} ${t}: ${JSON.stringify(picks)} switch ${ms} ms`)
      const check = (ok, msg) => { if (!ok) { fails++; console.log('  FAIL', w, t, msg) } }
      check(picks.overflow === 'none', 'overflow ' + picks.overflow)
      check(m.small.length === 0, 'Fitts: controls under 24 px: ' + m.small.slice(0, 5).join(', '))
      check(m.tight === 0, 'Fitts: ' + m.tight + ' control pairs closer than 4 px')
      check(m.lowN === 0, 'contrast under the WCAG floor on ' + m.lowN + ' texts: ' + m.low.join('; '))
      check(m.big.length === 0, 'Miller: more than 9 sibling controls in ' + m.big.join('; '))
      check(ms <= 400, 'Doherty: tab switch took ' + ms + ' ms')
      check(m.nav <= 7, 'Hick: ' + m.nav + ' nav items')
      check(m.ctas <= 1, 'Von Restorff: ' + m.ctas + ' primary actions')
      check(m.jakob.length === 0, 'Jakob: same label, different height: ' + m.jakob.join('; '))
    }
    if (errs.length) { fails++; console.log('  FAIL page errors', errs.slice(0, 3)) }
    await p.close()
  }
  await b.close()
  console.log(fails ? `pagelens_check: ${fails} failures` : 'pagelens_check: all passed')
  process.exit(fails ? 1 : 0)
})()
