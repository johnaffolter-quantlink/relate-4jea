/* sovctx schedule layer: set up and schedule a watch on any item with a few clicks, no technical words.
 *
 * Inlined into the explorer's module script by sovctx.export (placeholder __SCHEDULE_JS__), after workspace.js, so it shares
 * `Q`, `el`, `go`, `esc` and `SOV` with the template. The first half is pure (no DOM, no Relate): the rule model, the
 * plain-language sentence, zone-aware next run times and catch-up. It runs under Node (tests/test_schedule_js.py).
 * The second half builds the panel and the runner and only runs in the page.
 *
 * What a run is here: a bounded read of the graph (the same evidence the Evidence view shows), compared with the last
 * run by a digest of the result. No model call and nothing leaves the machine. It runs while the page is open and
 * catches up once when it opens. Running while the page is closed needs the local helper (openspec/changes/simple-schedule).
 * Every word on screen is a label (group `sched` in ontology/ui-bindings.json); a missing label shows its key, so a gap is visible.
 */

/* ------------------------------------------------------------------ pure core */

const SCHED_SCHEMA = 'sovctx-schedule/0.1'
const EVERY = ['once', 'day', 'weekday', 'week', 'month']
const ON_CHANGE = ['changed', 'always', 'quiet']
const SINKS = ['list', 'canvas', 'file']
const DAY_KEYS = ['sun', 'mon', 'tue', 'wed', 'thu', 'fri', 'sat']

const pad2 = (n) => String(n).padStart(2, '0')
const parseTime = (s) => { const m = /^([01]\d|2[0-3]):([0-5]\d)$/.exec(String(s || '')); return m ? { h: +m[1], m: +m[2] } : null }

/** The rule is a small structured value, never a cron string. Returns {ok} or {ok:false, key} where key is an error label. */
function validateRule(r) {
  if (!r || !EVERY.includes(r.every)) return { ok: false, key: 'err.every' }
  const t = parseTime(r.at)
  if (!t || t.m % 15) return { ok: false, key: 'err.time' }
  if (r.every === 'week' && !(Array.isArray(r.days) && r.days.length && r.days.every((d) => Number.isInteger(d) && d >= 0 && d <= 6))) return { ok: false, key: 'err.days' }
  if (r.every === 'month' && !(Number.isInteger(r.dom) && r.dom >= 1 && r.dom <= 28)) return { ok: false, key: 'err.dom' }
  if (r.every === 'once' && !/^\d{4}-\d\d-\d\d$/.test(String(r.date || ''))) return { ok: false, key: 'err.date' }
  return { ok: true }
}

/** Clock text for a stored "HH:MM": 9:00 AM. Fixed format so the same rule always reads the same. */
const clockText = (at) => { const t = parseTime(at); if (!t) return String(at); const h = t.h % 12 || 12; return h + ':' + pad2(t.m) + (t.h < 12 ? ' AM' : ' PM') }
const ordinal = (n) => n + (n % 100 >= 11 && n % 100 <= 13 ? 'th' : ['th', 'st', 'nd', 'rd'][n % 10] || 'th')

/** The sentence a person reads back. `t(key)` returns label text; pieces use {time}, {days}, {date}, {ord}. */
function summarize(rule, onChange, t) {
  const fill = (s, v) => s.replace(/\{(\w+)\}/g, (_, k) => (v[k] == null ? '' : v[k]))
  const when = fill(t('sum.' + rule.every), {
    time: clockText(rule.at),
    days: (rule.days || []).slice().sort((a, b) => a - b).map((d) => t('day.' + DAY_KEYS[d])).join(', '),
    date: rule.date, ord: ordinal(rule.dom || 1),
  })
  return when + ' ' + t('tail.' + (ON_CHANGE.includes(onChange) ? onChange : 'changed'))
}

/* --- time zones: a wall-clock time in a named zone to an instant, without a library --- */
const zoneParts = (ms, tz) => {
  const f = new Intl.DateTimeFormat('en-US', { timeZone: tz, hourCycle: 'h23', year: 'numeric', month: 'numeric', day: 'numeric', hour: 'numeric', minute: 'numeric', second: 'numeric' })
  const o = {}; f.formatToParts(ms).forEach((p) => { o[p.type] = +p.value })
  return o
}
const zoneOffset = (ms, tz) => { const p = zoneParts(ms, tz); return Date.UTC(p.year, p.month - 1, p.day, p.hour, p.minute, p.second) - Math.floor(ms / 1000) * 1000 }

/** Wall time -> instant. A time skipped by a clock change runs at the first moment after the gap; a repeated time runs the first time. */
function wallToInstant(y, mo, d, h, mi, tz) {
  const guess = Date.UTC(y, mo - 1, d, h, mi)
  let inst = guess - zoneOffset(guess, tz)
  const back = zoneParts(inst, tz)
  if (back.hour === h && back.minute === mi && back.day === d) {
    const early = inst - 3600000, e = zoneParts(early, tz) // the earlier of two equal wall times, if the hour repeats
    return e.hour === h && e.minute === mi && e.day === d ? early : inst
  }
  return inst // inside a gap the old offset already lands after it (02:30 becomes 03:30)
}

/** The next `n` run instants (ms) strictly after `fromMs`, in the person's zone. */
function nextRuns(rule, fromMs, n, tz) {
  const out = [], t = parseTime(rule.at)
  if (!validateRule(rule).ok) return out
  const start = zoneParts(fromMs, tz)
  let day = Date.UTC(start.year, start.month - 1, start.day)
  for (let i = 0; i < 800 && out.length < n; i++, day += 86400000) {
    const c = new Date(day), y = c.getUTCFullYear(), mo = c.getUTCMonth() + 1, d = c.getUTCDate(), dow = c.getUTCDay()
    const hit = rule.every === 'day' || (rule.every === 'weekday' && dow >= 1 && dow <= 5) || (rule.every === 'week' && rule.days.includes(dow)) ||
      (rule.every === 'month' && d === rule.dom) || (rule.every === 'once' && rule.date === y + '-' + pad2(mo) + '-' + pad2(d))
    if (!hit) continue
    const at = wallToInstant(y, mo, d, t.h, t.m, tz)
    if (at > fromMs) out.push(at)
  }
  return out
}

/** Runs that came due between the last run (or creation) and now. Catch-up runs once, however many were missed. */
function dueRuns(s, nowMs) {
  if (s.paused) return null
  const since = Date.parse(s.lastRunAt || s.createdAt)
  if (!(since <= nowMs)) return null
  const all = []
  let from = since
  for (let i = 0; i < 400; i++) { const r = nextRuns(s.rule, from, 1, s.tz); if (!r.length || r[0] > nowMs) break; all.push(r[0]); from = r[0] }
  if (!all.length) return null
  const due = all[all.length - 1]
  return { due, missed: all.length - 1, runId: s.id + '@' + new Date(due).toISOString() }
}

/** What a run compares: small counts from the evidence, so the change can be said in words. */
const evidenceFacts = (ev) => ({
  label: ev.node.label, supports: ev.supports.length, supportsStale: ev.supports.filter((x) => x.stale).length,
  dependents: ev.dependents.n, dependentsStale: ev.dependents.stale, events: ev.events.length,
})
/** Words for the difference between two fact sets; null when nothing changed. */
function describeChange(prev, next, t) {
  if (!prev) return null
  const parts = []
  const diff = (k, key) => { const d = next[k] - prev[k]; if (d) parts.push(t(key + (d > 0 ? '.more' : '.fewer')).replace('{n}', Math.abs(d))) }
  diff('dependentsStale', 'chg.stale'); diff('dependents', 'chg.deps'); diff('supportsStale', 'chg.supstale'); diff('events', 'chg.events')
  return parts.length ? parts.join('; ') : null
}

/** Bring a helper's results into the page's list. The page owns the list; the file only adds runs it has not seen (by run id). */
function mergeResults(local, remote) {
  let added = 0
  const schedules = local.map((s) => {
    const r = remote.find((x) => x.id === s.id && x.target && x.target.id === s.target.id)
    if (!r) return s
    const seen = new Set((s.history || []).map((h) => h.runId).filter(Boolean))
    const fresh = (r.history || []).filter((h) => h.runId && !seen.has(h.runId))
    if (!fresh.length) return s
    added += fresh.length
    const history = [...(s.history || []), ...fresh].sort((a, b) => String(b.at).localeCompare(String(a.at))).slice(0, 10)
    const newer = Date.parse(r.lastRunAt || 0) > Date.parse(s.lastRunAt || 0)
    return { ...s, history, lastRunAt: newer ? r.lastRunAt : s.lastRunAt, last: newer && r.last ? r.last : s.last }
  })
  return { schedules, added }
}

/** Checks an envelope read from storage or a file: anything off is dropped, never run. */
function validateSchedule(s) {
  if (!s || typeof s.id !== 'string' || !s.id || !s.target || s.target.kind !== 'node' || typeof s.target.id !== 'string') return false
  return validateRule(s.rule).ok && ON_CHANGE.includes(s.onChange) && SINKS.includes(s.sink) && typeof s.tz === 'string' && !isNaN(Date.parse(s.createdAt))
}
function validateEnvelope(env) {
  if (!env || env.schema !== SCHED_SCHEMA || !Array.isArray(env.schedules)) return []
  return env.schedules.filter(validateSchedule)
}

if (typeof module !== 'undefined' && module.exports) {
  module.exports = { SCHED_SCHEMA, validateRule, summarize, nextRuns, dueRuns, describeChange, evidenceFacts, validateSchedule, validateEnvelope, mergeResults, clockText, wallToInstant, ordinal }
}

/* ------------------------------------------------------------------ the panel and the runner (page only) */
function installSchedule() {
  const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n }
  const KEY = 'sovctx-schedules-v1'
  const T = (k, v) => { const x = SOV.labelFor(k, false, 'sched'); let s = x == null ? k : x; if (v) for (const n in v) s = s.split('{' + n + '}').join(v[n]); return s }
  const tz = () => { try { return Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC' } catch (e) { return 'UTC' } }
  const store = {
    all: [],
    load() { try { this.all = validateEnvelope(JSON.parse(localStorage.getItem(KEY) || 'null')) } catch (e) { this.all = [] } return this.all },
    save() { try { localStorage.setItem(KEY, JSON.stringify({ schema: SCHED_SCHEMA, schedules: this.all })) } catch (e) { /* blocked storage: schedules live for this page only */ } },
  }
  const subs = new Set(); const notify = () => subs.forEach((f) => f())
  const nodeText = (id) => { try { const r = Q('MATCH (n {id: $id}) RETURN coalesce(n.text, n.name, n.id) AS t LIMIT 1', { id })[0]; return r ? String(r.t).slice(0, 80) : null } catch (e) { return null } }
  const newId = () => 's' + Date.now().toString(36) + Math.random().toString(36).slice(2, 6)

  /** One run: read the evidence, compare its digest with the last one, say so in words. Never throws. */
  async function runOnce(s, why, runId, onPhase) {
    const at = new Date().toISOString()
    let res
    const phase = async (k) => { if (onPhase) { onPhase(k); await new Promise((r) => setTimeout(r, 260)) } }
    try {
      await phase('read')
      const ev = SOV.loadEvidence(s.target.id)
      if (!ev) res = { state: 'failed', text: T('err.gone') }
      else {
        await phase('compare')
        const facts = evidenceFacts(ev), digest = await sovDigest(canonicalJson(facts))
        if (!s.last) res = { state: 'first', text: T('res.first.note'), facts, digest }
        else if (digest === s.last.digest) res = { state: 'same', text: T('res.same.note'), facts, digest }
        else res = { state: 'changed', text: describeChange(s.last.facts, facts, T) || T('res.changed.note'), facts, digest }
      }
    } catch (e) { res = { state: 'failed', text: T('err.run') } }
    await phase('save')
    s.lastRunAt = at
    if (res.state !== 'failed') s.last = { digest: res.digest, facts: res.facts }
    s.history = [{ at, state: res.state, text: res.text, why, runId }, ...(s.history || [])].slice(0, 10)
    store.save(); notify()
    return res
  }
  let running = false
  async function catchUp() {
    if (running) return
    running = true
    try {
      for (const s of store.all) {
        const d = dueRuns(s, Date.now())
        if (!d || (s.history || []).some((h) => h.runId === d.runId)) continue
        if (navigator.locks) await navigator.locks.request('sovctx-run-' + d.runId, { ifAvailable: true }, async (lock) => { if (lock) await runOnce(s, d.missed ? T('res.caught', { n: d.missed + 1 }) : '', d.runId) })
        else await runOnce(s, '', d.runId)
      }
    } finally { running = false }
  }

  /** The watch strip: what the run is doing now, in one line, then the result and what to do with it. */
  const PHASES = ['read', 'compare', 'save']
  function strip(parent, target) {
    const box = el('div', 'sched-strip'); box.setAttribute('role', 'status'); box.setAttribute('aria-live', 'polite')
    const bar = el('div', 'sched-bar'), fill = el('i'); bar.append(fill)
    const line = el('p', 'sched-line'), acts = el('div', 'sov-actions')
    box.append(bar, line, acts); parent.append(box)
    return {
      phase(k) { const i = PHASES.indexOf(k); fill.style.width = Math.round(((i + 1) / (PHASES.length + 1)) * 100) + '%'; line.textContent = T('strip.' + k); acts.textContent = '' },
      done(res) {
        fill.style.width = '100%'; box.dataset.state = res.state
        line.textContent = ''; line.append(el('span', 'tag' + (res.state === 'changed' ? ' amber' : res.state === 'failed' ? ' red' : ''), T('res.' + res.state)), document.createTextNode(' ' + res.text))
        acts.textContent = ''
        if (res.state === 'failed') return
        const b = (label, fn) => { const x = el('button', null, label); x.type = 'button'; x.onclick = fn; acts.append(x) }
        b(T('strip.pin'), () => { close(); window.__cvAdd = target.id; go('canvas') })
        b(T('strip.open'), () => { close(); go('graph', target.id) })
      },
    }
  }

  /* --- panel --- */
  const host = el('div'); host.id = 'sov-sched'; host.hidden = true; host.setAttribute('role', 'dialog'); host.setAttribute('aria-modal', 'true'); host.setAttribute('aria-label', 'Schedule')
  document.body.append(host)
  let back = null, onLeave = null // onLeave: what the open panel needs stopped when it closes or another takes its place
  const lockScroll = (on) => { document.documentElement.style.overflow = on ? 'hidden' : '' }
  const close = () => { if (onLeave) { const f = onLeave; onLeave = null; f() } host.hidden = true; host.textContent = ''; lockScroll(false); if (back && back.focus) back.focus() }
  host.addEventListener('keydown', (e) => { // keep Tab inside the dialog
    if (e.key !== 'Tab') return
    const f = [...host.querySelectorAll('button:not([disabled]),select,input:not([hidden]),a[href]')].filter((n) => n.offsetParent !== null)
    if (!f.length) return
    const first = f[0], last = f[f.length - 1]
    if (e.shiftKey && (document.activeElement === first || !host.contains(document.activeElement))) { e.preventDefault(); last.focus() }
    else if (!e.shiftKey && (document.activeElement === last || !host.contains(document.activeElement))) { e.preventDefault(); first.focus() }
  })
  addEventListener('keydown', (e) => { if (e.key === 'Escape' && !host.hidden) { e.preventDefault(); close() } })

  const seg = (name, options, value, onPick) => { // one row of large buttons, one chosen
    const g = el('div', 'sched-seg'); g.setAttribute('role', 'radiogroup'); g.setAttribute('aria-label', name)
    options.forEach(([v, label, icon]) => { const b = el('button', null, label); b.type = 'button'; b.setAttribute('role', 'radio'); b.setAttribute('aria-checked', String(v === value)); if (icon) b.insertAdjacentHTML('afterbegin', icon); b.onclick = () => onPick(v); g.append(b) })
    return g
  }
  const IC = {
    clock: '<svg class="ico" viewBox="0 0 16 16" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" aria-hidden="true"><circle cx="8" cy="8" r="6"/><path d="M8 5v3l2 1.5"/></svg>',
    play: '<svg class="ico" viewBox="0 0 16 16" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round" aria-hidden="true"><path d="M5 3l8 5-8 5z"/></svg>',
    pause: '<svg class="ico" viewBox="0 0 16 16" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" aria-hidden="true"><path d="M6 3v10M10 3v10"/></svg>',
    trash: '<svg class="ico" viewBox="0 0 16 16" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" aria-hidden="true"><path d="M3 4.5h10M6.5 4.5V3h3v1.5M4.5 4.5l.5 8.5h6l.5-8.5"/></svg>',
  }
  const dateStr = (ms, z) => new Intl.DateTimeFormat('en-US', { timeZone: z, weekday: 'short', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' }).format(ms)

  const TEMPLATES = { watch: { every: 'day', at: '09:00' }, weekly: { every: 'week', days: [1], at: '09:00' } }

  SOV.openSchedule = (target, existing) => {
    const z = tz(), tgt = target ? { kind: 'node', id: target.id } : (existing && existing.target)
    if (!tgt) return
    back = document.activeElement
    const s = existing ? JSON.parse(JSON.stringify(existing)) : { id: newId(), target: tgt, rule: { every: 'weekday', at: '09:00' }, onChange: 'changed', sink: 'list', tz: z, createdAt: new Date().toISOString(), paused: false, history: [] }
    const name = nodeText(tgt.id) || tgt.id
    const draw = () => {
      host.textContent = ''
      const r = s.rule, ok = validateRule(r)
      const head = el('div', 'sched-head'); head.append(el('h2', null, T('title')))
      const x = el('button', 'sched-x'); x.type = 'button'; x.setAttribute('aria-label', T('cancel')); x.textContent = '×'; x.onclick = close; head.append(x)
      host.append(head)
      const row = (label, ...kids) => { const d = el('div', 'sched-row'); d.append(el('h3', null, label), ...kids); host.append(d) }
      row(T('what'), el('p', 'sched-what', name))
      const tplBar = el('div', 'sched-seg'); [['watch', T('tpl.watch')], ['weekly', T('tpl.weekly')]].forEach(([k, label]) => { const b = el('button', null, label); b.type = 'button'; b.onclick = () => { s.rule = JSON.parse(JSON.stringify(TEMPLATES[k])); s.onChange = 'changed'; draw() }; tplBar.append(b) })
      row(T('templates'), tplBar)
      row(T('how'), seg(T('how'), EVERY.map((k) => [k, T('every.' + k)]), r.every, (v) => { r.every = v; if (v === 'week' && !r.days) r.days = [1]; if (v === 'month' && !r.dom) r.dom = 1; if (v === 'once' && !r.date) r.date = new Date(Date.now() + 86400000).toISOString().slice(0, 10); draw() }))
      if (r.every === 'week') row(T('days'), (() => { const g = el('div', 'sched-seg'); [1, 2, 3, 4, 5, 6, 0].forEach((d) => { const b = el('button', null, T('day.' + DAY_KEYS[d])); b.type = 'button'; b.setAttribute('aria-pressed', String(r.days.includes(d))); b.onclick = () => { r.days = r.days.includes(d) ? r.days.filter((q) => q !== d) : [...r.days, d]; draw() }; g.append(b) }); return g })())
      if (r.every === 'month') { const sel = el('select'); sel.setAttribute('aria-label', T('dom')); for (let d = 1; d <= 28; d++) { const o = el('option', null, ordinal(d)); o.value = d; o.selected = d === r.dom; sel.append(o) } sel.onchange = () => { r.dom = +sel.value; draw() }; row(T('dom'), sel) }
      if (r.every === 'once') { const inp = el('input'); inp.type = 'date'; inp.value = r.date || ''; inp.setAttribute('aria-label', T('date')); inp.onchange = () => { r.date = inp.value; draw() }; row(T('date'), inp) }
      const times = []; for (let m = 0; m < 1440; m += 15) times.push(pad2(Math.floor(m / 60)) + ':' + pad2(m % 60))
      const tsel = el('select'); tsel.setAttribute('aria-label', T('at')); times.forEach((v) => { const o = el('option', null, clockText(v)); o.value = v; o.selected = v === r.at; tsel.append(o) }); tsel.onchange = () => { r.at = tsel.value; draw() }
      row(T('at'), tsel)
      row(T('change'), seg(T('change'), ON_CHANGE.map((k) => [k, T('change.' + k)]), s.onChange, (v) => { s.onChange = v; draw() }))
      row(T('where'), seg(T('where'), SINKS.map((k) => [k, T('sink.' + k)]), s.sink, (v) => { s.sink = v; draw() }))
      const sum = el('p', 'sched-sum'); sum.setAttribute('aria-live', 'polite')
      if (ok.ok) {
        sum.textContent = summarize(r, s.onChange, T)
        const nx = nextRuns(r, Date.now(), 3, s.tz)
        host.append(sum, el('p', 'stat', T('next') + ': ' + (nx.length ? nx.map((m) => dateStr(m, s.tz)).join(' · ') : T('next.none'))))
      } else { sum.textContent = T(ok.key); sum.classList.add('bad'); host.append(sum) }
      host.append(el('p', 'stat', T('private')))
      const bar = el('div', 'sov-actions sched-foot')
      const save = el('button', 'sched-go'); save.type = 'button'; save.insertAdjacentHTML('afterbegin', IC.clock); save.append(T('save')); save.disabled = !ok.ok
      save.onclick = () => { s.tz = z; const i = store.all.findIndex((q) => q.id === s.id); if (i >= 0) store.all[i] = s; else store.all.push(s); store.save(); notify(); close() }
      const test = el('button'); test.type = 'button'; test.insertAdjacentHTML('afterbegin', IC.play); test.append(T('runnow'))
      const out = el('div'); let w = null
      test.onclick = async () => { out.textContent = ''; w = strip(out, tgt); test.disabled = true; const copy = { ...s, last: null, history: [] }; const res = await runOnce(copy, '', undefined, w.phase); w.done(res); test.disabled = false }
      const cancel = el('button'); cancel.type = 'button'; cancel.append(T('cancel')); cancel.onclick = close
      bar.append(save, test, cancel); host.append(out, bar)
    }
    draw(); host.hidden = false; lockScroll(true)
    const first = host.querySelector('.sched-seg button'); first && first.focus()
  }

  /** The list of schedules: pause, edit, delete, last result, next run. */
  SOV.mountSchedules = (box) => {
    const draw = () => {
      box.textContent = ''
      box.append(el('h2', null, T('list.title')))
      if (!store.all.length) { box.append(el('p', 'stat', T('list.empty'))); return }
      const files = el('div', 'sov-actions'), note = el('p', 'stat'); note.setAttribute('role', 'status')
      const save = el('button'); save.type = 'button'; save.append(T('file.save'))
      save.onclick = () => { const blob = new Blob([JSON.stringify({ schema: SCHED_SCHEMA, schedules: store.all }, null, 2)], { type: 'application/json' }); const a = el('a'); a.href = URL.createObjectURL(blob); a.download = 'schedules.json'; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 4000) }
      const pick = el('input'); pick.type = 'file'; pick.accept = 'application/json,.json'; pick.hidden = true
      const load = el('button'); load.type = 'button'; load.append(T('file.load')); load.onclick = () => pick.click()
      pick.onchange = async () => {
        try {
          const env = JSON.parse(await pick.files[0].text())
          if (!env || env.schema !== SCHED_SCHEMA || !Array.isArray(env.schedules)) throw new Error('shape')
          const m = mergeResults(store.all, env.schedules)
          if (!m.added) { note.textContent = T('file.none'); return }
          store.all = m.schedules; store.save(); notify(); note.textContent = T('file.loaded', { n: m.added })
        } catch (e) { note.textContent = T('file.bad') }
      }
      files.append(save, load, pick); box.append(files, note, el('p', 'stat', T('file.help')))
      store.all.forEach((s) => {
        const card = el('section', 'sov-sec'), h = nodeText(s.target.id) || s.target.id
        card.append(el('h3', null, h), el('p', 'stat', summarize(s.rule, s.onChange, T)))
        const nx = s.paused ? [] : nextRuns(s.rule, Date.now(), 1, s.tz)
        card.append(el('p', 'stat', T('next') + ': ' + (s.paused ? T('paused') : nx.length ? dateStr(nx[0], s.tz) : T('next.none'))))
        const last = (s.history || [])[0]
        if (last) { const p = el('p', 'sched-res'); p.append(el('span', 'tag' + (last.state === 'changed' ? ' amber' : last.state === 'failed' ? ' red' : ''), T('res.' + last.state)), document.createTextNode(' ' + last.text)); card.append(p) }
        const bar = el('div', 'sov-actions')
        const btn = (icon, label, fn) => { const b = el('button'); b.type = 'button'; b.setAttribute('aria-label', label); b.title = label; b.insertAdjacentHTML('afterbegin', icon); b.append(label); b.onclick = fn; bar.append(b) }
        btn(IC.play, T('runnow'), async () => { const w = strip(card, s.target); const res = await runOnce(s, '', undefined, w.phase); if (!card.isConnected) return; w.done(res) })
        btn(s.paused ? IC.play : IC.pause, s.paused ? T('resume') : T('pause'), () => { s.paused = !s.paused; if (!s.paused) s.lastRunAt = new Date().toISOString(); store.save(); notify() })
        btn(IC.clock, T('edit'), () => SOV.openSchedule(null, s))
        if (last && last.state === 'changed' && s.sink === 'canvas') btn(IC.play, T('sink.canvas.act'), () => { window.__cvAdd = s.target.id; go('canvas') })
        if (last && s.sink === 'file') btn(IC.play, T('sink.file.act'), () => { const blob = new Blob([JSON.stringify({ schema: SCHED_SCHEMA, schedule: s }, null, 2)], { type: 'application/json' }); const a = el('a'); a.href = URL.createObjectURL(blob); a.download = 'schedule-' + s.id + '.json'; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 4000) })
        btn(IC.trash, T('delete'), () => { store.all = store.all.filter((q) => q.id !== s.id); store.save(); notify() })
        card.append(bar); box.append(card)
      })
    }
    subs.add(draw); draw()
    return () => subs.delete(draw)
  }

  /** The one dialog shell, for other layers too (forecast cards): a title, a close button, the focus trap, the scroll lock. */
  /** The six panels that open from one another: [id, opener, label group, label key]. Each panel's dialog lists the other five. */
  const PANEL_NAV = [['agents', 'openAgents', 'ag', 'btn'], ['runs', 'openRuns', 'ru', 'btn'], ['review', 'openReview', 'rq', 'btn'], ['calendar', 'openCalendar', 'cal', 'btn'], ['forecasts', 'openForecasts', 'fc', 'btn'], ['schedules', 'openSchedules', 'sched', 'list.title']]
  SOV.panel = (title, fill, id) => {
    if (onLeave) { const f = onLeave; onLeave = null; f() } // another panel is open: stop what it was running
    back = back && !host.hidden ? back : document.activeElement
    host.textContent = ''; onLeave = null
    host.setAttribute('aria-label', title)
    const head = el('div', 'sched-head'), body = el('div')
    const x = el('button', 'sched-x'); x.type = 'button'; x.setAttribute('aria-label', T('cancel')); x.textContent = '×'; x.onclick = close
    head.append(el('h2', null, title), x)
    const stop = fill(body, close, head, x)
    if (typeof stop === 'function') onLeave = stop
    const nav = el('nav', 'sched-nav'); nav.setAttribute('aria-label', T('nav'))
    PANEL_NAV.filter(([k, fn]) => k !== id && SOV[fn]).forEach(([, fn, g, key]) => { const b = el('button', 'sched-link'); b.type = 'button'; b.append(SOV.labelFor(key, false, g) || key); b.onclick = () => SOV[fn](); nav.append(b) })
    host.append(head, nav, body); host.hidden = false; lockScroll(true); x.focus()
  }

  /** The list in its own dialog, opened from the header button or the palette. */
  SOV.openSchedules = () => SOV.panel(T('list.title'), (box) => {
    const stop = SOV.mountSchedules(box)
    box.querySelector('h2') && box.querySelector('h2').remove()
    markSeen()
    return stop
  }, 'schedules')

  /* a visible way in: an icon in the header with a count of changes you have not looked at */
  const unseen = () => store.all.filter((s) => { const h = (s.history || [])[0]; return h && h.state === 'changed' && h.at > (localStorage.getItem(KEY + '-seen') || '') }).length
  const markSeen = () => { try { localStorage.setItem(KEY + '-seen', new Date().toISOString()) } catch (e) { /* blocked storage */ } paintBadge() }
  const hdr = document.querySelector('body>header')
  const btn = el('button', 'sov-sched-btn'); btn.type = 'button'; btn.insertAdjacentHTML('afterbegin', IC.clock)
  const badge = el('span', 'sov-badge'); btn.append(badge)
  const paintBadge = () => { const n = unseen(); badge.textContent = n ? String(n) : ''; badge.hidden = !n; const label = T('list.title') + (n ? ': ' + T('badge', { n }) : ''); btn.setAttribute('aria-label', label); btn.title = label }
  btn.onclick = () => SOV.openSchedules()
  /* drag any node link onto the clock to schedule it; the Schedule button and the palette are the keyboard way */
  document.addEventListener('dragstart', (e) => { const a = e.target.closest && e.target.closest('a.node[data-id]'); if (a && e.dataTransfer) { e.dataTransfer.setData('text/x-sovctx-id', a.dataset.id); e.dataTransfer.effectAllowed = 'link' } })
  const dragId = (e) => e.dataTransfer && [...(e.dataTransfer.types || [])].includes('text/x-sovctx-id')
  btn.addEventListener('dragover', (e) => { if (dragId(e)) { e.preventDefault(); e.dataTransfer.dropEffect = 'link'; btn.classList.add('drop') } })
  btn.addEventListener('dragleave', () => btn.classList.remove('drop'))
  btn.addEventListener('drop', (e) => { btn.classList.remove('drop'); if (!dragId(e)) return; e.preventDefault(); SOV.openSchedule({ id: e.dataTransfer.getData('text/x-sovctx-id') }) })
  if (hdr) hdr.append(btn)
  subs.add(paintBadge)

  SOV.schedules = () => store.all.slice()
  SOV.nodeInfo = (id) => { try { const r = Q('MATCH (n {id: $id}) RETURN coalesce(n.text, n.name, n.id) AS t, labels(n)[0] AS k LIMIT 1', { id })[0]; return r ? { text: String(r.t).slice(0, 80), kind: String(r.k || '') } : null } catch (e) { return null } }
  store.load(); paintBadge()
  setTimeout(() => { paintBadge(); catchUp() }, 1500) // labels are readable by then, so the button's name is a word, not a key
  setTimeout(paintBadge, 6000)
  setInterval(catchUp, 60000)
}
