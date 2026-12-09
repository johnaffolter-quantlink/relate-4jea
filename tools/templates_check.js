// Run every template through the real controls. Parse every Python example and execute one read-only example.
const assert = require('node:assert/strict');
const { spawnSync } = require('node:child_process');
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const path = require('node:path');
const root = path.resolve(__dirname, '..');
const file = 'file://' + path.resolve(process.argv[2] || path.join(root, 'explorer', 'standalone.html'));
(async () => {
  const b = await chromium.launch({ executablePath: process.env.CHROME, args: ['--no-sandbox'] });
  try {
    for (const width of [1280, 320]) {
      const p = await b.newPage({ viewport: { width, height: 800 } });
      const errors = [];
      p.on('pageerror', (e) => errors.push(e.message));
      await p.addInitScript(() => localStorage.setItem('sovctx-notice-v1', '1'));
      await p.goto(file + '#templates');
      await p.waitForSelector('#tp-sel', { timeout: 120000 });
      const ids = await p.locator('#tp-sel option').evaluateAll((els) => els.map((e) => e.value));
      assert.ok(ids.length > 0, 'no templates');
      for (const [i, id] of ids.entries()) {
        await p.selectOption('#tp-sel', id);
        await p.click('#tp-run');
        await p.waitForFunction(() => /^\d+ rows?, /.test(document.querySelector('#tp-stat').textContent) || document.querySelector('#tp-stat').textContent.startsWith('Check this') || document.querySelector('#tp-out .err'));
        assert.equal(await p.locator('#tp-out .err').count(), 0, id);
        assert.match(await p.locator('#tp-stat').innerText(), /^\d+ rows?, /, id);
        await p.click('[data-tab="call"]');
        const call = JSON.parse(await p.locator('#tp-alt').innerText());
        assert.equal(call.arguments.template_id, id);
        await p.click('[data-tab="code"]');
        const code = await p.locator('#tp-alt').innerText();
        assert.ok(code.includes('read_only=True'), id);
        const check = spawnSync(process.env.PYTHON || 'python3', ['-c', 'import ast,sys; ast.parse(sys.stdin.read())'], { input: code, encoding: 'utf8' });
        assert.equal(check.status, 0, `${id}: ${check.stderr}`);
        if (width === 1280 && i === 0) {
          const run = spawnSync(process.env.PYTHON || 'python3', ['-c', code + '\nassert rows\nconn.close()'], { cwd: root, encoding: 'utf8' });
          assert.equal(run.status, 0, run.stderr);
        }
        assert.equal(await p.evaluate(() => document.documentElement.scrollWidth > innerWidth + 1), false, id);
      }
      await p.selectOption('#tp-sel', 'latest-events');
      await p.fill('[data-k="n"]', '2.5');
      await p.click('#tp-run');
      assert.match(await p.locator('#tp-stat').innerText(), /whole number/);
      assert.equal(await p.locator('#tp-out .err').count(), 0);
      assert.deepEqual(errors, []);
      console.log(`templates_check: ${width}, ${ids.length} templates, tool calls and Python examples passed`);
      await p.close();
    }
  } finally { await b.close(); }
})().catch((e) => { console.error(e); process.exitCode = 1; });
