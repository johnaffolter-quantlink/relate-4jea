// WCAG checks on the reading/query views, including a real parse-error state. This is not an audit of every interaction.
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const { default: AxeBuilder } = require(process.env.AXE_MODULE || '@axe-core/playwright');
const fs = require('node:fs');
const path = require('node:path');
const file = 'file://' + path.resolve(process.argv[2] || path.join(__dirname, '..', 'explorer', 'standalone.html'));
(async () => {
  const b = await chromium.launch({ executablePath: process.env.CHROME, args: ['--no-sandbox'] });
  const results = [];
  try {
    for (const theme of ['light', 'dark']) for (const width of [1280, 320]) {
      const ctx = await b.newContext({ viewport: { width, height: 800 } });
      const p = await ctx.newPage();
      await p.addInitScript(() => localStorage.setItem('sovctx-notice-v1', '1'));
      await p.goto(file + '#overview');
      await p.waitForSelector('#door-q', { timeout: 120000 });
      await p.evaluate((t) => document.documentElement.dataset.theme = t, theme);
      for (const view of ['overview', 'answer', 'align', 'guides', 'why', 'templates', 'error']) {
        if (view === 'error') {
          await p.fill('#tp-cy', 'THIS IS NOT CYPHER');
          await p.click('#tp-run');
          await p.waitForSelector('#tp-out .err');
        } else {
          await p.evaluate((v) => location.hash = v, view);
          await p.waitForTimeout(150);
          if (view === 'answer') { await p.fill('#door-q', 'What changed in C.R.S. 5-12-102?'); await p.press('#door-q', 'Enter'); }
        }
        const r = await new AxeBuilder({ page: p }).withTags(['wcag2a', 'wcag2aa', 'wcag21aa']).analyze();
        results.push({ theme, width, view, violations: r.violations });
        console.log(`a11y_check: ${theme} ${width} ${view}, ${r.violations.length} violations`);
      }
      await ctx.close();
    }
  } finally { await b.close(); }
  if (process.env.SOVCTX_A11Y_REPORT) fs.writeFileSync(process.env.SOVCTX_A11Y_REPORT, JSON.stringify(results, null, 2));
  const bad = results.filter((r) => r.violations.length);
  if (bad.length) { console.error(JSON.stringify(bad.map((r) => ({ ...r, violations: r.violations.map((v) => ({ id: v.id, nodes: v.nodes.map((n) => n.target) })) })), null, 2)); process.exitCode = 1; }
})().catch((e) => { console.error(e); process.exitCode = 1; });
