// Runs every guide cell on the page (WASM) and fails unless each matches its recorded output.
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const path = require('path');
const file = 'file://' + path.resolve(process.argv[2] || path.join(__dirname, '..', 'explorer', 'standalone.html'));
(async () => {
  const b = await chromium.launch({ executablePath: process.env.CHROME, args: ['--no-sandbox'] });
  const p = await b.newPage();
  const errs = [];
  p.on('pageerror', (e) => errs.push(e.message));
  await p.addInitScript(() => localStorage.setItem('sovctx-notice-v1', '1'));
  await p.goto(file);
  await p.waitForSelector('#nav .tab', { timeout: 120000 });
  await p.waitForTimeout(2500);
  let bad = 0;
  for (const g of ['law', 'finance', 'health', 'agents']) {
    await p.evaluate((g) => (location.hash = 'guides'), g);
    await p.waitForTimeout(500);
    await p.click(`[data-g="${g}"]`);
    await p.waitForSelector('#gd-all');
    await p.click('#gd-all');
    await p.waitForTimeout(800);
    const st = await p.$$eval('[data-s]', (e) => e.map((x) => x.textContent));
    const ok = st.filter((t) => t.includes('matches the recorded result')).length;
    console.log(g, `${ok}/${st.length} cells match`, ok !== st.length ? JSON.stringify(st) : '');
    if (ok !== st.length) bad++;
  }
  console.log('page errors', errs.length);
  await b.close();
  process.exit(bad || errs.length ? 1 : 0);
})();
