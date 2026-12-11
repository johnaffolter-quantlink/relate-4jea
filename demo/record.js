// Record a silent, captioned draft of the real offline page. Review the result before submitting it.
// CHROME=/path/to/chrome PLAYWRIGHT_MODULE=/path/to/playwright node demo/record.js /absolute/output-directory
// Then: ffmpeg -i OUTPUT/demo.webm -c:v libx264 -pix_fmt yuv420p -movflags +faststart OUTPUT/demo.mp4
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const path = require('node:path');
const fs = require('node:fs');
const out = path.resolve(process.argv[2] || 'demo-recording');
fs.mkdirSync(out, { recursive: true });
const file = 'file://' + path.resolve(__dirname, '..', 'explorer', 'standalone.html');
(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROME, args: ['--no-sandbox'] });
  let context, page;
  try {
  context = await browser.newContext({ viewport: { width: 1280, height: 800 }, recordVideo: { dir: out, size: { width: 1280, height: 800 } } });
  page = await context.newPage();
  const errors = [];
  page.on('pageerror', (e) => errors.push(e.message));
  await page.addInitScript(() => localStorage.setItem('sovctx-notice-v1', '1'));
  const caption = async (text) => page.evaluate((text) => {
    let e = document.getElementById('demo-caption');
    if (!e) {
      e = document.createElement('aside');
      e.id = 'demo-caption';
            e.style.cssText = 'position:fixed;z-index:100;left:224px;right:16px;top:6px;height:52px;box-sizing:border-box;display:flex;align-items:center;justify-content:center;padding:0 20px;border:1px solid var(--line);border-radius:var(--r-md);background:var(--ink);color:var(--paper);font:500 16px/1.3 var(--ui);text-align:center;pointer-events:none';
      document.body.appendChild(e);
    }
    e.textContent = text;
  }, text);
  const scene = async (hash, text, action, ms = 10000) => {
    await page.evaluate((hash) => location.hash = hash, hash);
    await page.waitForTimeout(250);
    if (action) await action();
    await caption(text);
    await page.waitForTimeout(ms);
  };
    await page.goto(file + '#overview');
    await page.waitForSelector('#door-q', { timeout: 120000 });
    await scene('overview', 'Is what you relied on still true? One graph connects each decision to its support.', null, 8000);
    await scene('answer', 'One question workspace: Question, Templates, Query and Trace.', async () => {
      await page.fill('#door-q', 'What changed in C.R.S. 5-12-102?'); await page.press('#door-q', 'Enter');
    });
    await caption('Open a source, then return to the same question and execution.');
    await page.locator('#door-out .cv-btn').first().click(); await page.waitForTimeout(8000);
    await scene('trace', 'Trace the actual route, statement, parameters and rows. Full native checks are a separate optional execution.');
    await scene('trace', 'Open that query, change it and record a distinct run.', async () => {
      await page.locator('.trace-query button').first().click(); await page.fill('#query-cy', 'RETURN 7 AS count');
      await page.locator('#query-parameters').evaluate(e => e.open = true); await page.fill('#query-params', '{}'); await page.click('#query-run');
    });
    await scene('trace', 'The edited query has its own evidence and trace. The original answer stays available.', null, 6000);
    await scene('answer', 'An absent source asks back; it does not substitute another law.', async () => {
      await page.fill('#door-q', 'What changed in Cal. Penal Code 339?'); await page.press('#door-q', 'Enter');
    }, 8000);
    await scene('guides', 'Finance connects tax rules to statutes shared with court decisions.', async () => {
      await page.click('[data-g="finance"]'); await page.click('#gd-all');
    }, 8000);
    await scene('guides', 'Health uses the same dependency pattern with synthetic data. These examples are not medical advice.', async () => {
      await page.click('[data-g="health"]'); await page.click('#gd-all');
    }, 8000);
    await scene('replay', 'A recorded agent run shows shared queries and leases reducing duplicate work.', async () => { if (await page.locator('#rp-play').innerText() === 'Play') await page.click('#rp-play'); }, 8000);
    await scene('answer', 'Offline graph queries, CLI and MCP. Public code and repeatable checks. Information only; not advice.', async () => { await page.fill('#door-q', 'What changed in C.R.S. 5-12-102?'); await page.press('#door-q', 'Enter'); }, 6000);
    if (errors.length) throw new Error(errors.join('\n'));
  } finally {
    const video = page && page.video();
    if (context) await context.close();
    if (video) await video.saveAs(path.join(out, 'demo.webm'));
    await browser.close();
  }
  console.log('Recorded demo.webm. Review and approve the final cut before submission.');
})().catch((e) => { console.error(e); process.exitCode = 1; });
