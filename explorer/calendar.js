/* sovctx schedule calendar: one week of schedule runs, an "Up next" strip and a kind filter. Read-only.
 *
 * Inlined by sovctx.export (placeholder __CALENDAR_JS__) after schedule.js, so it shares `nextRuns` and `wallToInstant`
 * with it; under Node they come from `require('./schedule.js')` (tests/test_calendar_js.py). Schedules live in the page
 * (`SOV.schedules()`), so nothing is baked in at export. The pure core takes `now` and the zone as input and never reads the clock.
 * A run's state is a word, not only a colour: upcoming, first look, same, changed, failed, not run (missed), paused.
 * Moving a run's time is Edit on the schedule (the keyboard way); drag is not built. Every word is a label (group `cal`).
 */

/* ------------------------------------------------------------------ pure core */

const CAL = typeof require !== 'undefined' && typeof module !== 'undefined' && module.exports ? require('./schedule.js') : { nextRuns, wallToInstant }
const DAY_MS = 86400000

/** Wall date parts of an instant in a zone. */
const calParts = (ms, tz) => {
  const o = {}
  new Intl.DateTimeFormat('en-US', { timeZone: tz, hourCycle: 'h23', year: 'numeric', month: 'numeric', day: 'numeric' }).formatToParts(ms).forEach((p) => { o[p.type] = +p.value })
  return o
}

/** Midnight (in tz) of the Monday on or before the instant. */
function weekStart(ms, tz) {
  const p = calParts(ms, tz), dow = new Date(Date.UTC(p.year, p.month - 1, p.day)).getUTCDay()
  const c = new Date(Date.UTC(p.year, p.month - 1, p.day - ((dow + 6) % 7)))
  return CAL.wallToInstant(c.getUTCFullYear(), c.getUTCMonth() + 1, c.getUTCDate(), 0, 0, tz)
}

/** The week start `n` weeks after (or before, n < 0) another; always a midnight, even across a clock change. */
function shiftWeek(startMs, n, tz) {
  const p = calParts(startMs, tz), c = new Date(Date.UTC(p.year, p.month - 1, p.day + 7 * n))
  return CAL.wallToInstant(c.getUTCFullYear(), c.getUTCMonth() + 1, c.getUTCDate(), 0, 0, tz)
}

/** The state of one occurrence: what the run said, else not run (past), paused or upcoming. */
function runState(s, due, nowMs) {
  const h = (s.history || []).find((x) => x.runId === s.id + '@' + new Date(due).toISOString())
  if (h) return h.state
  if (s.paused) return 'paused'
  return due <= nowMs ? 'missed' : 'upcoming'
}

/**
 * The week as seven days. `info(targetId)` gives {text, kind}. Each day lists its runs by time; `nowBefore` is the index
 * of the first run still to come on today (so the now line sits before it), or -1 when today is not in this week.
 */
function weekModel(schedules, startMs, nowMs, tz, info, { kind = '' } = {}) {
  const days = []
  for (let i = 0; i < 7; i++) days.push({ i, start: shiftWeek(startMs, 0, tz) + 0, events: [], nowBefore: -1, today: false })
  const base = calParts(startMs, tz), baseDay = Date.UTC(base.year, base.month - 1, base.day)
  days.forEach((d) => { d.start = CAL.wallToInstant(...[new Date(baseDay + d.i * DAY_MS)].map((c) => [c.getUTCFullYear(), c.getUTCMonth() + 1, c.getUTCDate()])[0], 0, 0, tz) })
  const end = shiftWeek(startMs, 1, tz)
  for (const s of schedules) {
    const t = info(s.target.id) || { text: s.target.id, kind: '' }
    if (kind && t.kind !== kind) continue
    for (const due of CAL.nextRuns(s.rule, startMs - 1, 400, s.tz)) {
      if (due >= end) break
      const p = calParts(due, tz), i = Math.round((Date.UTC(p.year, p.month - 1, p.day) - baseDay) / DAY_MS)
      if (i >= 0 && i < 7) days[i].events.push({ key: s.id + '@' + due, sid: s.id, target: s.target.id, text: t.text, kind: t.kind, at: due, state: runState(s, due, nowMs) })
    }
  }
  const np = calParts(nowMs, tz), ni = Math.round((Date.UTC(np.year, np.month - 1, np.day) - baseDay) / DAY_MS)
  days.forEach((d) => { d.events.sort((a, b) => a.at - b.at || a.key.localeCompare(b.key)) })
  if (ni >= 0 && ni < 7) { days[ni].today = true; const k = days[ni].events.findIndex((e) => e.at > nowMs); days[ni].nowBefore = k < 0 ? days[ni].events.length : k }
  return { start: startMs, end, days }
}

/** The next `n` runs across every running schedule, soonest first. */
function upNext(schedules, nowMs, n, info) {
  const out = []
  for (const s of schedules) {
    if (s.paused) continue
    const t = info(s.target.id) || { text: s.target.id, kind: '' }
    CAL.nextRuns(s.rule, nowMs, n, s.tz).forEach((at) => out.push({ key: s.id + '@' + at, sid: s.id, target: s.target.id, text: t.text, kind: t.kind, at }))
  }
  return out.sort((a, b) => a.at - b.at || a.key.localeCompare(b.key)).slice(0, n)
}

/** Kinds present among the schedules' targets, sorted. */
const kindsOf = (schedules, info) => [...new Set(schedules.map((s) => (info(s.target.id) || {}).kind).filter(Boolean))].sort()

/** "Dec 14 – Dec 20" for the week that starts at startMs. */
function rangeText(startMs, tz) {
  const f = (ms) => new Intl.DateTimeFormat('en-US', { timeZone: tz, month: 'short', day: 'numeric' }).format(ms)
  return f(startMs) + ' – ' + f(shiftWeek(startMs, 1, tz) - 3600000)
}

if (typeof module !== 'undefined' && module.exports) module.exports = { weekStart, shiftWeek, runState, weekModel, upNext, kindsOf, rangeText }

/* ------------------------------------------------------------------ the calendar (page only) */
function installCalendar() {
  const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n }
  const fill = (s, v) => s.replace(/\{(\w+)\}/g, (_, k) => (v && v[k] != null ? v[k] : ''))
  const T = (k, v) => { const x = SOV.labelFor(k, false, 'cal'); return fill(x == null ? k : x, v) }
  const tz = () => { try { return Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC' } catch (e) { return 'UTC' } }
  const info = (id) => (SOV.nodeInfo ? SOV.nodeInfo(id) : null)
  const clock = (ms, z) => new Intl.DateTimeFormat('en-US', { timeZone: z, hour: 'numeric', minute: '2-digit' }).format(ms)
  const dayName = (ms, z) => new Intl.DateTimeFormat('en-US', { timeZone: z, weekday: 'long', month: 'short', day: 'numeric' }).format(ms)
  const when = (ms, z) => new Intl.DateTimeFormat('en-US', { timeZone: z, weekday: 'short', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' }).format(ms)

  function open(body) {
    const z = tz(), all = (SOV.schedules ? SOV.schedules() : []), now = Date.now()
    let start = weekStart(now, z), kind = ''
    if (!all.length) { body.append(el('p', 'stat', T('empty'))); return }
    const strip = el('div', 'cal-up'), bar = el('div', 'cal-bar'), sel = el('select'), range = el('span', 'cal-range'), grid = el('div', 'cal-grid')
    sel.setAttribute('aria-label', T('kind.all')); range.setAttribute('aria-live', 'polite')
    const o0 = el('option', null, T('kind.all')); o0.value = ''; sel.append(o0)
    kindsOf(all, info).forEach((k) => { const o = el('option', null, k); o.value = k; sel.append(o) })
    const btn = (label, fn, cls) => { const b = el('button', 'ru-page' + (cls ? ' ' + cls : ''), label); b.type = 'button'; b.onclick = fn; return b }
    const prev = btn('‹', () => { start = shiftWeek(start, -1, z); draw() }), next = btn('›', () => { start = shiftWeek(start, 1, z); draw() })
    prev.setAttribute('aria-label', T('prev')); next.setAttribute('aria-label', T('next'))
    bar.append(btn(T('today'), () => { start = weekStart(Date.now(), z); draw() }), prev, next, range, sel)
    sel.onchange = () => { kind = sel.value; draw() }

    const edit = (sid) => { const s = all.find((x) => x.id === sid); if (s && SOV.openSchedule) SOV.openSchedule(null, s) }
    const state = (st) => el('span', 'tag' + (st === 'changed' ? ' amber' : st === 'failed' || st === 'missed' ? ' red' : ''), T('st.' + st))

    const upNow = upNext(all, now, 4, info)
    strip.append(el('h3', 'ag-h', T('up.h')))
    const cards = el('ul', 'cal-cards')
    if (!upNow.length) strip.append(el('p', 'stat', T('up.none')))
    upNow.forEach((u) => {
      const li = el('li'), b = el('button', 'rq-card'); b.type = 'button'
      b.append(el('b', null, u.text), el('small', null, when(u.at, z) + (u.kind ? ' · ' + u.kind : '')))
      b.onclick = () => edit(u.sid); li.append(b); cards.append(li)
    })
    if (upNow.length) strip.append(cards)

    function draw() {
      const m = weekModel(all, start, Date.now(), z, info, { kind })
      range.textContent = T('range', { r: rangeText(start, z) }); grid.textContent = ''
      m.days.forEach((d) => {
        const sec = el('section', 'cal-day'), h = el('h3', 'cal-dh', dayName(d.start, z)); if (d.today) { sec.dataset.today = ''; h.append(' · ', el('span', null, T('today.tag'))) }
        sec.append(h)
        const ul = el('ul', 'cal-ev')
        const line = () => { const li = el('li', 'cal-now'); li.setAttribute('role', 'separator'); li.append(T('now')); return li }
        d.events.forEach((e, i) => {
          if (d.today && d.nowBefore === i) ul.append(line())
          const li = el('li'), b = el('button', 'rq-card'); b.type = 'button'
          const top = el('span', 'cal-top'); top.append(el('b', null, clock(e.at, z)), state(e.state))
          b.append(top, el('span', null, e.text)); if (e.kind) b.append(el('small', null, e.kind))
          b.onclick = () => edit(e.sid); li.append(b); ul.append(li)
        })
        if (d.today && d.nowBefore === d.events.length) ul.append(line())
        if (!d.events.length && !d.today) ul.append(el('li', 'stat', T('day.none')))
        sec.append(ul); grid.append(sec)
      })
    }
    body.append(el('p', 'stat', T('sub')), strip, bar, grid, el('p', 'stat', T('foot')))
    draw()
  }

  SOV.openCalendar = () => SOV.panel(T('title'), (body) => open(body), 'calendar')
}
