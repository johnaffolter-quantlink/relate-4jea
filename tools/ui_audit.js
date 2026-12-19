// Design audit on the offline page: type sizes, weights, heading faces, off-grid spacing, control heights, clipping.
// node tools/ui_audit.js [--max-sizes 5 --max-weights 3 --max-off-grid 0.03] [path]   (exit 1 when a limit is broken)
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const path = require('path');
const fs = require('fs');
const VIEWPORTS = [[1920, 1080], [1440, 900], [1280, 800], [1024, 800], [768, 900], [390, 800], [320, 800]];
const shots = process.env.SOVCTX_SCREENSHOTS;
if (shots) fs.mkdirSync(shots, { recursive: true });
const arg = (k, d) => { const i = process.argv.indexOf(k); return i > 0 ? +process.argv[i + 1] : d; };
const LIM = { sizes: arg('--max-sizes', 5), weights: arg('--max-weights', 3), off: arg('--max-off-grid', 0.03), faces: 1 };
const fileArg = process.argv.slice(2).find((a, i, v) => !a.startsWith('--') && !(v[i - 1] || '').startsWith('--'));
const file = 'file://' + path.resolve(fileArg || path.join(__dirname, '..', 'explorer', 'standalone.html'));
const TABS = ['canvas', 'landscape', 'builder', 'lanes', 'overview', 'answer', 'law', 'finance', 'health', 'assurance', 'trace', 'why', 'spacetime', 'map', 'timeline', 'align', 'paths', 'graph', 'schema', 'replay', 'lab', 'templates', 'guides'];
const views = process.env.SOVCTX_AUDIT_VIEWS ? process.env.SOVCTX_AUDIT_VIEWS.split(',') : TABS;
if (views.some((v) => !TABS.includes(v))) throw new Error('Unknown audit view');
// Subtab names that differ from the page title they open (the Review queue is titled Review).
const SUBTAB_ONLY = ['Queue', 'Chat'];
const TITLES = { canvas: 'Canvas', landscape: 'Landscape', builder: 'Build', lanes: 'Radar', overview: 'Overview', answer: 'Question', law: 'Law', finance: 'Finance', health: 'Health (synthetic)', assurance: 'Proofs and specs', why: 'Review', spacetime: 'Space and time', map: 'Map', timeline: 'Timeline', align: 'Alignment', paths: 'Paths', graph: 'Graph', schema: 'Model', replay: 'Agent replay', lab: 'Query', trace: 'Trace', templates: 'Templates', guides: 'Guides' };
(async () => {
  const b = await chromium.launch({ executablePath: process.env.CHROME, args: ['--no-sandbox'] });
  const sizes = new Map(), weights = new Map(), heads = new Map(), ctl = new Map(), clipped = [], offs = [];
  let spacing = 0, off = 0, errs = [];
  for (const theme of ['light', 'dark']) for (const [w, h] of VIEWPORTS) {
    const p = await b.newPage({ viewport: { width: w, height: h } });
    p.on('pageerror', (e) => errs.push(e.message));
    p.on('console', (m) => m.type() === 'error' && errs.push(m.text()));
    await p.addInitScript(() => localStorage.setItem('sovctx-notice-v1', '1'));
    await p.goto(file);
    await p.waitForSelector('html[data-ready=true]', { timeout: 120000 });
    await p.evaluate((t) => document.documentElement.dataset.theme = t, theme);
    await p.waitForTimeout(2500);
    for (const t of views) {
      if (t === 'trace') { await p.evaluate(() => location.hash = 'answer'); await p.waitForSelector('#door-q'); await p.fill('#door-q', 'What changed in C.R.S. 5-12-102?'); await p.press('#door-q', 'Enter'); }
      await p.evaluate((t) => (location.hash = t), t);
      await p.waitForTimeout(900);
      const identity = await p.evaluate(() => document.querySelector('body>header h1').textContent);
      if (identity !== TITLES[t]) throw new Error(`${theme} ${w} ${t}: rendered ${identity}, expected ${TITLES[t]}`);
      if (!process.env.SOVCTX_AUDIT_VIEWS) {
        const labels = await p.locator('#nav .subtabs [role=tab]').allTextContents();
        for (const label of labels) if (!Object.values(TITLES).includes(label) && !SUBTAB_ONLY.includes(label)) throw new Error(`Navigation view missing from audit: ${label}`);
      }
      if (shots) await p.screenshot({ path: path.join(shots, `${theme}-${w}-${t}.png`) });
      const r = await p.evaluate(() => {
        const vis = (e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0 && getComputedStyle(e).visibility !== 'hidden'; };
        const out = { sizes: {}, weights: {}, heads: {}, ctl: {}, clipped: [], off: [], spacing: 0, offN: 0 };
        for (const e of document.querySelectorAll('main *, #app *, #qa *, #nav *')) {
          if (!vis(e)) continue;
          const cs = getComputedStyle(e);
          if (e.matches('select,input:not([type]),input[type=text],input[type=search],input[type=number],input[type=date]') && e.getBoundingClientRect().height < 35.5) out.clipped.push(`${e.tagName.toLowerCase()}#${e.id}: field shorter than 36px`);
          if (e.matches('.hm b') && e.scrollWidth > e.clientWidth + 1) out.clipped.push(`metric value exceeds its column: ${e.textContent}`);
          if ([...e.childNodes].some((c) => c.nodeType === 3 && c.textContent.trim())) {
            out.sizes[cs.fontSize] = (out.sizes[cs.fontSize] || 0) + 1;
            out.weights[cs.fontWeight] = (out.weights[cs.fontWeight] || 0) + 1;
          }
          if (/^H[1-4]$/.test(e.tagName)) { const f = cs.fontFamily.split(',')[0].replace(/"/g, ''); out.heads[f] = (out.heads[f] || 0) + 1; }
          if (/^(BUTTON|INPUT|SELECT)$/.test(e.tagName) && e.type !== 'hidden' && e.type !== 'checkbox' && e.type !== 'radio' && !e.classList.contains('lnk')) {
            const k = Math.round(e.getBoundingClientRect().height); out.ctl[k] = (out.ctl[k] || 0) + 1;
          }
          for (const k of ['paddingTop', 'paddingRight', 'paddingBottom', 'paddingLeft', 'marginTop', 'marginBottom', 'rowGap', 'columnGap']) {
            const v = parseFloat(cs[k]);
            if (!(v > 0)) continue;
            out.spacing++;
            if (v % 4 !== 0) { out.offN++; if (out.off.length < 40) out.off.push(`${e.tagName.toLowerCase()}${e.className && typeof e.className === 'string' ? '.' + e.className.split(' ')[0] : ''} ${k}=${v}`); }
          }
          if (['hidden', 'clip'].includes(cs.overflowX) && e.scrollWidth > e.clientWidth + 1 && e.clientWidth > 0 && !/^(svg|path)$/i.test(e.tagName) && e.children.length === 0) out.clipped.push(`${e.tagName.toLowerCase()}.${(e.className || '').toString().split(' ')[0]}: ${(e.textContent || '').trim().slice(0, 30)}`);
        }
        out.hscroll = document.documentElement.scrollWidth > innerWidth + 1;
        out.errors = [...document.querySelectorAll('main .err')].filter(vis).map((e) => e.textContent);
        const mainTab = document.querySelector('#nav .tabs [aria-selected=true]');
        const selected = (vis(mainTab) ? mainTab : document.querySelector('#nav-toggle')).getBoundingClientRect();
        out.navClipped = selected.left < -1 || selected.right > innerWidth + 1;
        const sub = document.querySelector('#nav .subtabs [aria-selected=true]');
        if (sub && vis(sub)) { const r = sub.getBoundingClientRect(); out.navClipped ||= r.left < -1 || r.right > innerWidth + 1; }
        return out;
      });
      const add = (m, o) => { for (const [k, v] of Object.entries(o)) m.set(k, (m.get(k) || 0) + v); };
      add(sizes, r.sizes); add(weights, r.weights); add(heads, r.heads); add(ctl, r.ctl);
      spacing += r.spacing; off += r.offN;
      r.clipped.forEach((c) => clipped.push(`${theme} ${w} ${t} ${c}`));
      r.off.forEach((c) => offs.push(c));
      if (r.hscroll) clipped.push(`${theme} ${w} ${t} horizontal scroll`);
      if (r.navClipped) clipped.push(`${theme} ${w} ${t} active navigation offscreen`);
      r.errors.forEach((e) => errs.push(`${theme} ${w} ${t}: ${e}`));
    }
    await p.close();
  }
  await b.close();
  const top = (m) => [...m.entries()].sort((a, b) => b[1] - a[1]).map(([k, v]) => `${k}:${v}`).join('  ');
  const offTop = {};
  offs.forEach((o) => (offTop[o] = (offTop[o] || 0) + 1));
  console.log('font sizes  ', sizes.size, top(sizes));
  console.log('weights     ', weights.size, top(weights));
  console.log('heading face', top(heads));
  console.log('control hts ', top(ctl));
  console.log('off-grid    ', off, 'of', spacing, (off / spacing * 100).toFixed(1) + '%');
  console.log(Object.entries(offTop).sort((a, b) => b[1] - a[1]).slice(0, 14).map(([k, v]) => '  ' + k + ' x' + v).join('\n'));
  console.log('clipped/scroll', clipped.length, [...new Set(clipped)].slice(0, 8).join(' | '));
  console.log('page errors ', errs.length, [...new Set(errs)].slice(0, 3).join(' | '));
  console.log('view states ', views.length * 2 * VIEWPORTS.length, '(light/dark; ' + VIEWPORTS.map(v=>v[0]).join(', ') + ' px)');
  let bad = 0;
  const fail = (c, m) => { if (c) { bad++; console.log('FAIL', m); } };
  fail(sizes.size > LIM.sizes, `font sizes ${sizes.size} > ${LIM.sizes}`);
  fail(weights.size > LIM.weights, `weights ${weights.size} > ${LIM.weights}`);
  fail(heads.size > LIM.faces, `heading faces ${heads.size}`);
  fail(off / spacing > LIM.off, `off-grid ${(off / spacing * 100).toFixed(1)}% > ${LIM.off * 100}%`);
  fail(clipped.length > 0, 'clipped text, undersized fields or horizontal scroll');
  fail(errs.length > 0, 'page errors');
  process.exit(bad ? 1 : 0);
})();
