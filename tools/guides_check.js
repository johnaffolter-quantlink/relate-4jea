// Runs every guide cell on the page (WASM) and fails unless each matches its recorded output.
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const path = require('path');
const fs = require('fs');
const guides = ['law', 'finance', 'health', 'agents'].map((id) => JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'guides', id + '.json'), 'utf8')));
const file = 'file://' + path.resolve(process.argv[2] || path.join(__dirname, '..', 'explorer', 'standalone.html'));
(async () => {
  const b = await chromium.launch({ executablePath: process.env.CHROME, args: ['--no-sandbox'] });
  const p = await b.newPage();
  const errs = [];
  p.on('pageerror', (e) => errs.push(e.message));
  await p.addInitScript(() => localStorage.setItem('sovctx-notice-v1', '1'));
  await p.goto(file);
  await p.waitForSelector('html[data-ready=true]', { timeout: 120000 });
  await p.waitForTimeout(2500);
  let bad = 0;
  for (const guide of guides) {
    const g = guide.id;
    const expected = guide.cells.length + 1;
    if (!guide.cells.length || !guide.verify) throw new Error(g + ': no guide cells');
    await p.evaluate(() => (location.hash = 'guides'));
    await p.waitForTimeout(500);
    await p.click(`[data-g="${g}"]`);
    await p.waitForSelector('#gd-all');
    await p.click('#gd-all');
    await p.waitForFunction((n) => {
      const cells = [...document.querySelectorAll('[data-s]')];
      return cells.length === n && cells.every((e) => e.textContent.trim() || e.closest('section').querySelector('.err'));
    }, expected);
    const st = await p.$$eval('[data-s]', (e) => e.map((x) => x.textContent));
    const ok = st.filter((t) => t.includes('matches the recorded result')).length;
    console.log(g, `${ok}/${expected} cells match`, ok !== expected ? JSON.stringify(st) : '');
    if (ok !== expected) bad++;
  }
  console.log('page errors', errs.length);
  await b.close();
  process.exit(bad || errs.length ? 1 : 0);
})();
