// Exercise the actual question box and source buttons in Relate WASM, including missing/partial citations.
const assert = require('node:assert/strict');
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const path = require('node:path');
const file = 'file://' + path.resolve(process.argv[2] || path.join(__dirname, '..', 'explorer', 'standalone.html'));
const cases = [
  ['What changed in C.R.S. 5-12-102?', 'what_changed', true],
  ['What would break if C.R.S. 5-12-102 changed?', 'blast_radius', true],
  ['Is Williams v. Lara still good law?', 'good_law', true],
  ['What to review first in law?', 'review_queue', true],
  ['What to review first in finance?', 'review_queue', false],
  ['What changed in C.R.S. 12-102?', 'unclear', false],
  ['What changed in C.R.S. 999.999?', 'unclear', false],
  ['What changed in Cal. Penal Code 339?', 'unclear', false],
  ['What changed in Colorado Revised Statutes 5-12-102?', 'what_changed', true],
  ['Should I sue my landlord?', 'out_of_scope', false],
];
(async () => {
  const b = await chromium.launch({ executablePath: process.env.CHROME, args: ['--no-sandbox'] });
  try {
    for (const theme of ['light', 'dark']) for (const width of [1280, 390, 320]) {
      const p = await b.newPage({ viewport: { width, height: 800 } });
      const errors = [];
      p.on('pageerror', (e) => errors.push(e.message));
      await p.addInitScript(() => localStorage.setItem('sovctx-notice-v1', '1'));
      await p.goto(file + '#answer');
      await p.waitForSelector('#door-q', { timeout: 120000 });
      await p.evaluate((t) => document.documentElement.dataset.theme = t, theme);
      for (const [question, intent, sources] of cases) {
        await p.fill('#door-q', question);
        await p.press('#door-q', 'Enter');
        const result = await p.evaluate(() => ({
          intent: document.querySelector('#door-out').dataset.intent,
          why: document.querySelector('#door-why').textContent,
          errors: [...document.querySelectorAll('#door-out .cv-note.red')].map((e) => e.textContent),
          sources: document.querySelectorAll('#door-out .cv-btn').length,
          overflow: document.documentElement.scrollWidth > innerWidth + 1,
          inputWidth: document.querySelector('#door-q').getBoundingClientRect().width,
        }));
        assert.equal(result.intent, intent, question);
        assert.deepEqual(result.errors, [], question);
        assert.equal(result.sources > 0, sources, question);
        assert.equal(result.overflow, false, `${theme} ${width}: ${question}`);
        assert.ok(result.inputWidth >= 220, `${theme} ${width}: question input is too narrow`);
        if (question.includes('finance')) assert.match(await p.locator('#door-out').innerText(), /not investment, tax or accounting advice/i);
        if (sources) {
          await p.locator('#door-out .cv-btn').first().click();
          await p.waitForSelector('#gx-detail');
          assert.match(p.url(), /#graph/);
          if (width <= 800) await p.click('#nav-toggle');
          await p.click('#nav .tab[aria-label="Ask"]');
          await p.waitForSelector('#door-q');
          assert.equal(await p.inputValue('#door-q'), question, 'returning from a source must retain the question');
          assert.equal(await p.locator('#door-out').getAttribute('data-intent'), intent, 'returning from a source must restore the answer');
        }
      }
      if (width <= 800) await p.click('#nav-toggle');
      await p.locator('#nav .tab[aria-label="Ask"]').focus();
      await p.keyboard.press('End');
      if (width <= 800) await p.keyboard.press('Enter');
      assert.equal(await p.locator('#nav .tab[aria-label="Canvas"]').getAttribute('aria-selected'), 'true');
      if (width <= 800) await p.click('#nav-toggle');
      await p.keyboard.press('Home');
      if (width <= 800) await p.keyboard.press('Enter');
      assert.equal(await p.locator('#nav .tab[aria-label="Overview"]').getAttribute('aria-selected'), 'true');
      await p.evaluate(() => location.hash = 'law');
      await p.waitForFunction(() => document.querySelector('body>header h1').textContent === 'Law');
      await p.click('#ask-cta');
      assert.equal(await p.locator('#query-cy').isVisible(), true, 'Open the query must show its editor');
      assert.deepEqual(errors, []);
      console.log(`door_check: ${theme} ${width}, ${cases.length} questions and source navigation passed`);
      await p.close();
    }
    const fresh = await b.newPage({ viewport: { width: 320, height: 800 } });
    await fresh.goto(file + '#overview');
    await fresh.waitForSelector('#fr-ok', { timeout: 120000 });
    await fresh.keyboard.press('Tab');
    assert.equal(await fresh.evaluate(() => !!document.activeElement.closest('.firstrun')), true, 'first notice must retain focus');
    await fresh.keyboard.press('Shift+Tab');
    assert.equal(await fresh.evaluate(() => !!document.activeElement.closest('.firstrun')), true);
    await fresh.keyboard.press('Escape');
    assert.equal(await fresh.locator('.firstrun').count(), 0);
    assert.equal(await fresh.locator('#nav').evaluate((e) => e.inert), false);
    await fresh.close();
    console.log('door_check: first-visit notice focus and dismissal passed');
  } finally { await b.close(); }
})().catch((e) => { console.error(e); process.exitCode = 1; });
