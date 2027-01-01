// Walk the four panels (Agents, Runs, Review queue, Calendar) like a person, light and dark, at 1280 / 390 / 320 px, and fail on:
// page errors, horizontal overflow, targets under 24px, text under 4.5:1 contrast, a font size off the 12/14/16/20/28 scale,
// and a panel that does not open or close with Escape. Screenshots go to PANELS_OUT (default .panels-out, git-ignored).
// Real connections: the real store (review flags), a traced call log (build it with the page: PANELS_PAGE), and schedules seeded
// into the page's own storage the way the Schedule panel writes them. Usage: node tools/panels_check.js [page.html]
const assert = require('node:assert/strict');
const path = require('node:path');
const fs = require('node:fs');
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const file = 'file://' + path.resolve(process.argv[2] || process.env.PANELS_PAGE || path.join(__dirname, '..', 'explorer', 'standalone.html'));
const out = process.env.PANELS_OUT || path.join(__dirname, '..', '.panels-out');
fs.mkdirSync(out, { recursive: true });
const PANELS = [['agents', 'openAgents'], ['runs', 'openRuns'], ['review', 'openReview'], ['calendar', 'openCalendar']];

const seed = () => {
  const tz = Intl.DateTimeFormat().resolvedOptions().timeZone, made = new Date(Date.now() - 5 * 864e5).toISOString();
  localStorage.setItem('sovctx-notice-v1', '1');
  localStorage.setItem('sovctx-schedules-v1', JSON.stringify({ schema: 'sovctx-schedule/0.1', schedules: [
    { id: 's1', target: { kind: 'node', id: 'opinion:cap:9488519' }, rule: { every: 'day', at: '09:00' }, onChange: 'changed', sink: 'list', tz, createdAt: made, history: [] },
    { id: 's2', target: { kind: 'node', id: 'statute:Tex. Tax Code § 151.052' }, rule: { every: 'week', days: [5], at: '15:00' }, onChange: 'changed', sink: 'list', tz, createdAt: made, paused: true, history: [] },
  ] }));
};

// Runs in the page: findings inside the open dialog.
const audit = () => {
  const host = document.querySelector('#sov-sched'), bad = [], SIZES = new Set([12, 14, 16, 20, 28]);
  const rgb = (c) => (c.match(/[\d.]+/g) || []).slice(0, 4).map(Number);
  const lum = ([r, g, b]) => { const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4 }; return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b) };
  const bgOf = (n) => { for (; n; n = n.parentElement) { const c = rgb(getComputedStyle(n).backgroundColor); if (c.length === 3 || (c.length === 4 && c[3] > 0.9)) return c } return [255, 255, 255] };
  const name = (n) => (n.className && n.className.baseVal === undefined ? '.' + String(n.className).split(' ')[0] : n.tagName.toLowerCase())
  for (const n of host.querySelectorAll('*')) {
    const r = n.getBoundingClientRect(), s = getComputedStyle(n)
    if (!r.width || !r.height || s.visibility === 'hidden' || s.display === 'none' || n.closest('[hidden]')) continue
    if (n.matches('button,select,input,[role=tab]') && !n.closest('[hidden]') && (r.height < 24 || r.width < 24)) bad.push('target ' + name(n) + ' ' + Math.round(r.width) + 'x' + Math.round(r.height))
    const own = [...n.childNodes].some((c) => c.nodeType === 3 && c.textContent.trim())
    if (own) {
      const px = parseFloat(s.fontSize); if (!SIZES.has(Math.round(px))) bad.push('size ' + name(n) + ' ' + px)
      const fg = rgb(s.color), bg = bgOf(n)
      if (fg.length >= 3 && (fg[3] === undefined || fg[3] > 0.5)) { const a = lum(fg) + 0.05, b = lum(bg) + 0.05, ratio = Math.max(a, b) / Math.min(a, b); if (ratio < 4.5 && !n.disabled) bad.push('contrast ' + name(n) + ' ' + ratio.toFixed(2) + ' "' + n.textContent.trim().slice(0, 20) + '"') }
    }
  }
  const nav = [...host.querySelectorAll('.sched-nav button')].map((b) => b.textContent.trim())
  if (nav.length !== 5) bad.push('nav has ' + nav.length + ' links: ' + nav.join(','))
  const nb = host.querySelector('.sched-nav button'), h2 = host.querySelector('h2')
  if (nb && h2 && Math.abs(nb.getBoundingClientRect().left - h2.getBoundingClientRect().left) > 1) bad.push('switcher is not aligned with the title')
  const nv = host.querySelector('.sched-nav')
  if (nv && innerWidth <= 560 && nv.getBoundingClientRect().height > 60) bad.push('switcher takes more than one row on a phone')
  const words = host.innerText.match(/\b1 (days|calls|runs|flags|schedules|agents)\b|\b(statute|opinion|order|event):[A-Za-z]/g)
  if (words) bad.push('wording ' + [...new Set(words)].join(', '))
  if (document.documentElement.scrollWidth > innerWidth) bad.push('page overflows horizontally')
  if (host.scrollWidth > host.clientWidth + 1) bad.push('dialog overflows horizontally')
  return bad;
};

(async () => {
  const b = await chromium.launch({ executablePath: process.env.CHROME, args: ['--no-sandbox'] });
  const failures = [];
  try {
    for (const theme of ['light', 'dark']) for (const width of [1280, 390, 320]) {
      const p = await b.newPage({ viewport: { width, height: 800 } });
      const errors = []; p.on('pageerror', (e) => errors.push(e.message));
      await p.addInitScript(seed);
      await p.goto(file); await p.waitForSelector('html[data-ready=true]', { timeout: 120000 }); await p.waitForTimeout(1200);
      await p.evaluate((t) => { document.documentElement.dataset.theme = t }, theme);
      for (const [id, fn] of PANELS) {
        const tag = `${id} ${theme} ${width}`;
        await p.evaluate((f) => window.SOV[f](), fn); await p.waitForTimeout(250);
        const open = await p.evaluate(() => !document.querySelector('#sov-sched').hidden);
        if (!open) { failures.push(tag + ': did not open'); continue }
        if (id === 'agents') { await p.click('.ag-card:not(.ag-run)').catch(() => {}); await p.waitForTimeout(100) }
        if (id === 'runs') { const w = p.locator('.ru-row', { hasText: 'waiting for a decision' }); await ((await w.count()) ? w : p.locator('.ru-row')).first().click().catch(() => {}) }
        if (id === 'review') await p.click('.rq-card').catch(() => {});
        await p.waitForTimeout(150);
        await p.screenshot({ path: path.join(out, `${id}-${theme}-${width}.png`) });
        for (const f of await p.evaluate(audit)) failures.push(tag + ': ' + f);
        // step 4: the page only shows commands. A paused or capped agent shows pause / resume; a waiting run shows approve and decline.
        const cmds = await p.evaluate(() => [...document.querySelectorAll('#sov-sched .ag-cmd code')].map((c) => c.textContent));
        if (id === 'agents' && !cmds.some((c) => /^sovctx control (pause|resume) [a-z0-9-]+/.test(c))) failures.push(tag + ': no pause or resume command');
        if (id === 'runs' && process.env.PANELS_EXPECT_WAITING && !(cmds.length === 2 && /control approve \S+ --by YOUR_NAME$/.test(cmds[0]) && /control decline \S+ --by YOUR_NAME$/.test(cmds[1]))) failures.push(tag + ': waiting run lacks approve/decline commands: ' + cmds.join(' | '));
        await p.keyboard.press('Escape'); await p.waitForTimeout(150);
        if (await p.evaluate(() => !document.querySelector('#sov-sched').hidden)) failures.push(tag + ': Escape did not close');
      }
      if (errors.length) failures.push(`${theme} ${width}: page errors ${errors.join('; ')}`);
      await p.close();
    }
  } finally { await b.close() }
  const uniq = [...new Set(failures)];
  uniq.forEach((f) => console.log('FAIL', f));
  assert.equal(uniq.length, 0, `${uniq.length} panel findings`);
  console.log('panels_check: all passed (4 panels x light/dark x 1280/390/320)');
})().catch((e) => { console.error(e.message); process.exit(1) });
