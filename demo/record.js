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
      e.style.cssText = 'position:fixed;z-index:100;left:50%;bottom:72px;transform:translateX(-50%);width:80%;padding:16px 24px;border:1px solid var(--line);border-radius:var(--r-md);background:var(--ink);color:var(--paper);font:500 20px/1.4 var(--ui);text-align:center;pointer-events:none';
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
    await scene('overview', 'Is what you relied on still true? One Relate graph connects each decision to its support.');
    await scene('answer', 'Ask in plain words. The graph chooses an answer view from query templates.', async () => {
      await page.fill('#door-q', 'What changed in C.R.S. 5-12-102?');
      await page.press('#door-q', 'Enter');
    });
    await caption('Every answer shows its query and gives you a source to open. No model or server is needed.');
    await page.locator('#door-out .cv-btn').first().click();
    await page.waitForTimeout(10000);
    await scene('answer', 'If a source is absent, the page asks back. It does not substitute a different law.', async () => {
      await page.fill('#door-q', 'What changed in Cal. Penal Code 339?');
      await page.press('#door-q', 'Enter');
      await page.locator('#door-why').evaluate((e) => e.open = true);
    });
    await scene('why', 'Review groups flags by root cause. A flag means check the source; it is not a finding of bad law.');
    await scene('guides', 'Finance uses the same relationship: tax rules rest on statutes shared with court decisions.', async () => {
      await page.click('[data-g="finance"]');
      await page.click('#gd-all');
    });
    await scene('guides', 'Health shows the same pattern with synthetic data. These examples are not medical advice.', async () => {
      await page.click('[data-g="health"]');
      await page.click('#gd-all');
    });
    await scene('replay', 'A recorded agent run: shared queries and leases help the next agent avoid duplicate work.', async () => { if (await page.locator('#rp-play').innerText() === 'Play') await page.click('#rp-play'); });
    await scene('overview', 'Offline Relate WASM, CLI and MCP. Public code, a committed store and repeatable checks. Information only; not advice.');
    if (errors.length) throw new Error(errors.join('\n'));
  } finally {
    const video = page && page.video();
    if (context) await context.close();
    if (video) await video.saveAs(path.join(out, 'demo.webm'));
    await browser.close();
  }
  console.log('Recorded demo.webm. Review and approve the final cut before submission.');
})().catch((e) => { console.error(e); process.exitCode = 1; });
