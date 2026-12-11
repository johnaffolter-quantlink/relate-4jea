// Record the demo scenes in demo/scenes.json from the real offline page: one WebM and one PNG per scene, captions burned in.
// Raw material for John's own edit and voice-over; review every clip before using it. Never calls a model.
//
//   node demo/record.js OUTDIR [--scene ID[,ID]] [--brief FILE] [--repo URL] [--scenes FILE]
//   node demo/record.js --lint     check scenes.json and its selectors against explorer/standalone.html, no browser
//
// CHROME=/path/to/chrome and PLAYWRIGHT_MODULE=/path/to/playwright are optional, as in tools/*.js.
// Each clip starts at page creation; manifest.json gives trim_start (seconds of page boot and setup to cut) per scene.
// Exits non-zero if a selector or an expected text is missing, the page throws, or a scene id is unknown.
//   ffmpeg -ss TRIM_START -i OUTDIR/ID.webm -c:v libx264 -pix_fmt yuv420p -movflags +faststart -an OUTDIR/ID.mp4
const path = require('node:path');
const fs = require('node:fs');

const ROOT = path.resolve(__dirname, '..');
const PAGE = path.join(ROOT, 'explorer', 'standalone.html');
const TIMEOUT = 20000;
const MAX_CAPTION = 110;

function parseArgs(argv) {
  const o = { out: null, scenes: [], brief: null, repo: process.env.REPO_URL || 'https://github.com/johnaffolter-quantlink/relate-4jea', file: path.join(__dirname, 'scenes.json'), lint: false };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    const val = () => { if (i + 1 >= argv.length) throw new Error(a + ' needs a value'); return argv[++i]; };
    if (a === '--scene') o.scenes.push(...val().split(',').filter(Boolean));
    else if (a === '--brief') o.brief = path.resolve(val());
    else if (a === '--repo') o.repo = val();
    else if (a === '--scenes') o.file = path.resolve(val());
    else if (a === '--lint') o.lint = true;
    else if (a.startsWith('--')) throw new Error('unknown option ' + a);
    else o.out = path.resolve(a);
  }
  if (!o.lint && !o.out) throw new Error('usage: node demo/record.js OUTDIR [--scene ID] [--brief FILE] [--repo URL]');
  return o;
}

const STEP_KEYS = ['goto', 'ask', 'type', 'click', 'wait', 'expect', 'spotlight', 'scroll', 'open', 'hash', 'caption', 'pause', 'card'];
const SELECTOR_KEYS = ['type', 'click', 'wait', 'expect', 'spotlight', 'scroll', 'open'];

// Static check: every scene is well formed and every #id, .class and [data-x="v"] a selector names appears in the built page.
function lint(spec, opts) {
  const problems = [];
  const html = fs.existsSync(PAGE) ? fs.readFileSync(PAGE, 'utf8') : null;
  if (!html) problems.push('explorer/standalone.html is missing: run python3 -m sovctx.export wasm');
  const ids = new Set();
  let total = 0;
  for (const s of spec.scenes || []) {
    if (!s.id || ids.has(s.id)) problems.push('scene id missing or repeated: ' + s.id);
    ids.add(s.id);
    if (!(s.seconds > 0)) problems.push(s.id + ': seconds must be positive');
    if (!s.caption || s.caption.length > MAX_CAPTION) problems.push(s.id + ': caption must be one short line (' + MAX_CAPTION + ' characters at most)');
    total += s.seconds || 0;
    for (const step of [...(s.setup || []), ...(s.steps || [])]) {
      const k = Object.keys(step).filter((x) => STEP_KEYS.includes(x));
      if (k.length !== 1) problems.push(s.id + ': each step needs exactly one action, got ' + JSON.stringify(step));
      if (step.caption && step.caption.length > MAX_CAPTION) problems.push(s.id + ': caption too long: ' + step.caption);
      if (step.expect && !step.text) problems.push(s.id + ': expect needs text');
      if (step.match) try { new RegExp(step.match); } catch (e) { problems.push(s.id + ': bad match ' + step.match); }
      if (!html) continue;
      for (const sel of SELECTOR_KEYS.filter((x) => typeof step[x] === 'string').map((x) => step[x])) {
        const tokens = [...sel.matchAll(/#([\w-]+)|\.([\w-]+)|\[([\w-]+)(?:="([^"]*)")?\]/g)].flatMap((m) => [m[1], m[2], m[3], m[4]]).filter(Boolean);
        for (const t of tokens) if (!html.includes(t)) problems.push(s.id + ': selector ' + sel + ' names "' + t + '", which is not in explorer/standalone.html');
      }
    }
  }
  for (const id of opts.scenes) if (!ids.has(id)) problems.push('unknown scene ' + id + ' (have ' + [...ids].join(', ') + ')');
  return { problems, total };
}

const CAPTION_CSS = 'position:fixed;z-index:2147483646;left:50%;bottom:28px;transform:translateX(-50%);width:86%;padding:14px 24px;border:1px solid var(--line,#444);border-radius:var(--r-md,10px);background:var(--ink,#111);color:var(--paper,#fff);font:500 22px/1.4 var(--ui,system-ui,sans-serif);text-align:center;pointer-events:none;box-shadow:0 6px 24px rgba(0,0,0,.25)';
const CARD_CSS = 'position:fixed;z-index:2147483645;inset:0;display:flex;flex-direction:column;justify-content:center;gap:18px;padding:48px 72px 132px;background:#101418;color:#f2f4f6;font:400 22px/1.5 var(--ui,system-ui,sans-serif)';

async function caption(page, text) {
  await page.evaluate(([text, css]) => {
    let e = document.getElementById('demo-caption');
    if (!e) { e = document.createElement('aside'); e.id = 'demo-caption'; e.setAttribute('aria-hidden', 'true'); e.style.cssText = css; document.body.appendChild(e); }
    e.textContent = text;
  }, [text, CAPTION_CSS]);
}

async function need(page, sel, sceneId) {
  try { await page.waitForSelector(sel, { state: 'attached', timeout: TIMEOUT }); }
  catch (e) { throw new Error(sceneId + ': selector not found: ' + sel); }
}

function briefText(file) {
  const lines = fs.readFileSync(file, 'utf8').replace(/\x1b\[[0-9;]*m/g, '').replace(/\s+$/, '').split('\n');
  return lines.length > 22 ? lines.slice(0, 21).join('\n') + '\n... (' + (lines.length - 21) + ' more lines in brief-check.txt)' : lines.join('\n');
}

async function runStep(page, step, { scene, opts, file }) {
  if (step.goto != null) {
    await page.goto(file + step.goto);
    await page.waitForSelector('html[data-ready="true"]', { timeout: 180000 });
    await page.waitForTimeout(400);
  } else if (step.ask != null) {
    // Setup only: ask without the typing animation, then wait until the proof is the answer, not the opening example.
    await need(page, '#door-q', scene.id);
    await page.fill('#door-q', step.ask);
    await page.press('#door-q', 'Enter');
    await page.waitForFunction(() => document.querySelector('#chk-proof .chk-verdict') && !document.querySelector('#chk-proof .chk-ex'), null, { timeout: TIMEOUT })
      .catch(() => { throw new Error(scene.id + ': no verdict for "' + step.ask + '"'); });
  } else if (step.type != null) {
    await need(page, step.type, scene.id);
    const l = page.locator(step.type).first();
    await l.click();
    await l.fill('');
    if (l.pressSequentially) await l.pressSequentially(step.text, { delay: step.delay || 90 });
    else await l.type(step.text, { delay: step.delay || 90 });
  } else if (step.click != null) {
    await need(page, step.click, scene.id);
    let l = page.locator(step.click);
    if (step.hasText) l = l.filter({ hasText: step.hasText });
    if (step.match) l = l.filter({ hasText: new RegExp(step.match) });
    if (!(await l.count())) throw new Error(scene.id + ': no ' + step.click + ' with text ' + (step.hasText || step.match));
    await l.first().scrollIntoViewIfNeeded();
    await l.first().click();
    await page.waitForTimeout(500);
  } else if (step.wait != null) {
    await need(page, step.wait, scene.id);
  } else if (step.expect != null) {
    await need(page, step.expect, scene.id);
    try {
      await page.waitForFunction(([sel, text]) => [...document.querySelectorAll(sel)].some((e) => e.textContent.includes(text)), [step.expect, step.text], { timeout: TIMEOUT });
    } catch (e) {
      const got = await page.locator(step.expect).first().innerText().catch(() => '');
      throw new Error(scene.id + ': expected "' + step.text + '" in ' + step.expect + '; the page shows: ' + got.slice(0, 300));
    }
  } else if (step.spotlight != null || step.scroll != null) {
    const sel = step.spotlight || step.scroll;
    await need(page, sel, scene.id);
    await page.evaluate(([sel, mark]) => {
      document.querySelectorAll('[data-demo-spot]').forEach((e) => { e.style.outline = e.dataset.demoSpot; e.removeAttribute('data-demo-spot'); });
      const e = document.querySelector(sel);
      e.scrollIntoView({ block: 'center', behavior: 'smooth' });
      if (mark) { e.dataset.demoSpot = e.style.outline || ''; e.style.outline = '3px solid #e8590c'; e.style.outlineOffset = '6px'; }
    }, [sel, step.spotlight != null]);
    await page.waitForTimeout(700);
  } else if (step.open != null) {
    await need(page, step.open, scene.id);
    await page.evaluate((sel) => { const d = document.querySelector(sel); d.open = true; d.scrollIntoView({ block: 'center', behavior: 'smooth' }); }, step.open);
    await page.waitForTimeout(600);
  } else if (step.hash != null) {
    await page.evaluate((h) => { location.hash = h; }, step.hash);
    await page.waitForTimeout(600);
  } else if (step.caption != null) {
    await caption(page, step.caption);
  } else if (step.pause != null) {
    await page.waitForTimeout(step.pause);
  } else if (step.card != null) {
    const c = step.card;
    const body = c.file === '@brief' ? briefText(opts.brief) : '';
    const lines = (c.lines || []).map((x) => (x === '@repo' ? opts.repo : x));
    await page.evaluate(([title, lines, body, css]) => {
      const d = document.createElement('section');
      d.id = 'demo-card';
      d.style.cssText = css;
      const h = document.createElement('h2');
      h.textContent = title;
      h.style.cssText = 'margin:0;font:600 30px/1.3 ' + (body ? 'ui-monospace,Menlo,Consolas,monospace' : 'inherit');
      d.appendChild(h);
      for (const t of lines) { const p = document.createElement('p'); p.textContent = t; p.style.margin = '0'; d.appendChild(p); }
      if (body) { const pre = document.createElement('pre'); pre.textContent = body; pre.style.cssText = 'margin:0;font:400 14px/1.45 ui-monospace,Menlo,Consolas,monospace;white-space:pre;overflow:hidden'; d.appendChild(pre); }
      document.body.appendChild(d);
    }, [c.title || '', lines, body, CARD_CSS]);
  }
}

async function recordScene(browser, scene, opts, file) {
  const entry = { id: scene.id, caption: scene.caption, seconds: scene.seconds, status: 'ok', video: scene.id + '.webm', png: scene.id + '.png', trim_start: 0, recorded_seconds: 0, blocked_requests: [] };
  if (scene.needs === 'brief' && !(opts.brief && fs.existsSync(opts.brief))) {
    if (opts.brief) return { ...entry, status: 'failed', video: null, png: null, error: scene.id + ': --brief file not found: ' + opts.brief };
    return { ...entry, status: 'skipped', video: null, png: null, note: 'no --brief FILE given' };
  }
  const dir = fs.mkdtempSync(path.join(opts.out, '.tmp-' + scene.id + '-'));
  const size = { width: 1280, height: 720 };
  const context = await browser.newContext({ viewport: size, deviceScaleFactor: 1, recordVideo: { dir, size } });
  // Offline by construction: the page is one local file; any other request is refused and listed in the manifest.
  await context.setOffline(true);
  await context.route('**/*', (r) => {
    const u = r.request().url();
    if (/^(file|data|blob):/.test(u)) return r.continue();
    entry.blocked_requests.push(u);
    return r.abort();
  });
  await context.addInitScript(() => { try { localStorage.setItem('sovctx-notice-v1', '1'); localStorage.setItem('sovctx-tour-v1', '1'); } catch (e) { /* storage off */ } });
  const page = await context.newPage();
  const t0 = Date.now();
  const errors = [];
  page.on('pageerror', (e) => errors.push(e.message));
  try {
    for (const step of scene.setup || []) await runStep(page, step, { scene, opts, file });
    const start = Date.now();
    entry.trim_start = +((start - t0) / 1000).toFixed(2);
    await caption(page, scene.caption);
    for (const step of scene.steps || []) await runStep(page, step, { scene, opts, file });
    const left = scene.seconds * 1000 - (Date.now() - start);
    if (left > 0) await page.waitForTimeout(left);
    else entry.overrun_seconds = +(-left / 1000).toFixed(2);
    entry.recorded_seconds = +((Date.now() - start) / 1000).toFixed(2);
    if (errors.length) throw new Error(scene.id + ': page error: ' + errors.join(' | '));
  } catch (e) {
    entry.status = 'failed';
    entry.error = String(e.message || e);
  } finally {
    await page.screenshot({ path: path.join(opts.out, entry.png) }).catch(() => { entry.png = null; });
    const video = page.video();
    await context.close();
    if (video) await video.saveAs(path.join(opts.out, entry.video)).catch(() => { entry.video = null; });
    fs.rmSync(dir, { recursive: true, force: true });
  }
  return entry;
}

(async () => {
  const opts = parseArgs(process.argv.slice(2));
  const spec = JSON.parse(fs.readFileSync(opts.file, 'utf8'));
  const { problems, total } = lint(spec, opts);
  if (problems.length) throw new Error(problems.join('\n'));
  if (opts.lint) { console.log('scenes ok: ' + spec.scenes.length + ' scenes, ' + total + ' s'); return; }
  fs.mkdirSync(opts.out, { recursive: true });
  const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
  const browser = await chromium.launch({ executablePath: process.env.CHROME, args: ['--no-sandbox'] });
  const file = 'file://' + PAGE;
  const picked = opts.scenes.length ? spec.scenes.filter((s) => opts.scenes.includes(s.id)) : spec.scenes;
  const manifest = { page: 'explorer/standalone.html', viewport: '1280x720', offline: true, model_calls: 0, repo: opts.repo, scenes: [] };
  try {
    for (const scene of picked) {
      const entry = await recordScene(browser, scene, opts, file);
      manifest.scenes.push(entry);
      console.error(entry.id + ': ' + entry.status + (entry.error ? ' (' + entry.error + ')' : ''));
    }
  } finally {
    await browser.close();
  }
  manifest.total_seconds = manifest.scenes.filter((s) => s.status === 'ok').reduce((a, s) => a + s.seconds, 0);
  fs.writeFileSync(path.join(opts.out, 'manifest.json'), JSON.stringify(manifest, null, 1) + '\n');
  console.log(JSON.stringify(manifest, null, 1));
  if (manifest.scenes.some((s) => s.status === 'failed')) process.exitCode = 1;
})().catch((e) => { console.error(e.message || e); process.exitCode = 1; });
