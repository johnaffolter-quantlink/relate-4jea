/* sovctx forecast cards: a small honest forecast of the next period of a dataset, drawn as a band, with how it did in back-tests.
 *
 * Inlined by sovctx.export (placeholder __FORECASTS_JS__) after schedule.js; the data is `FORECASTS` (built by
 * micropredict.cards at export time, so the page needs no Python and sends nothing anywhere). The first half is pure and runs
 * under Node (tests/test_forecasts_js.py); the second half draws the cards in the shared dialog (SOV.panel).
 * Every word is a label (group `fc` in ontology/ui-bindings.json); a missing label shows its key.
 */

/* ------------------------------------------------------------------ pure core */

const fcNum = (v, kind) => (kind === 'level' ? (v * 100).toFixed(1) + '%' : Math.abs(v) >= 100 ? Math.round(v).toLocaleString('en-US') : Math.abs(v - Math.round(v)) < 0.05 ? String(Math.round(v)) : v.toFixed(1))

/** Points for the small chart: history line, back-tested band polygon, and the next-period dot and range bar. */
function chartModel(card, W, H, P) {
  const pts = card.points || [], f = card.forecast
  if (!f || pts.length < 2) return null
  const lows = pts.map((p) => p[2]).filter((v) => v != null), highs = pts.map((p) => p[3]).filter((v) => v != null)
  const lo = Math.min(f.low, ...pts.map((p) => p[1]), ...lows), hi = Math.max(f.high, ...pts.map((p) => p[1]), ...highs)
  const span = hi - lo || 1, n = pts.length // x slots: the history, then one for the forecast
  const X = (i) => P + (i * (W - 2 * P)) / n, Y = (v) => H - P - ((v - lo) / span) * (H - 2 * P)
  const banded = pts.every((p) => p[2] != null)
  const r = (v) => Math.round(v * 10) / 10
  return {
    line: pts.map((p, i) => r(X(i)) + ',' + r(Y(p[1]))).join(' '),
    band: banded ? pts.map((p, i) => r(X(i)) + ',' + r(Y(p[3]))).concat(pts.map((p, i) => [r(X(i)) + ',' + r(Y(p[2]))]).reverse().map((a) => a[0])).join(' ') : '',
    dot: { x: r(X(n)), y: r(Y(f.point)) },
    bar: { x: r(X(n)), y1: r(Y(f.high)), y2: r(Y(f.low)) },
    from: pts[0][0], to: f.period,
  }
}

/** The sentences under a card. `t(key)` returns label text with {name} slots left in. */
function cardWords(card, t) {
  const fill = (s, v) => s.replace(/\{(\w+)\}/g, (_, k) => (v[k] == null ? '' : v[k]))
  const f = card.forecast, bt = f.backtest, kind = card.kind
  const skill = Math.round(bt.skill * 100)
  return {
    next: fill(t('next'), { period: f.period }) + ': ' + fcNum(f.point, kind),
    range: fill(t('likely'), { low: fcNum(f.low, kind), high: fcNum(f.high, kind) }),
    method: t('method.' + f.method),
    backtest: fill(t('backtest'), { pct: Math.round(bt.coverage * 100), n: bt.scored, target: Math.round(f.coverage * 100) }),
    skill: skill >= 2 ? fill(t('skill.better'), { pct: skill }) : skill <= -2 ? t('skill.worse') : t('skill.same'),
    narrow: f.undercovers ? t('narrow') : '',
  }
}

if (typeof module !== 'undefined' && module.exports) module.exports = { fcNum, chartModel, cardWords }

/* ------------------------------------------------------------------ the cards (page only) */
function installForecasts(data) {
  const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n }
  const T = (k) => { const x = SOV.labelFor(k, false, 'fc'); return x == null ? k : x }
  const NS = 'http://www.w3.org/2000/svg'
  const svg = (tag, attrs) => { const n = document.createElementNS(NS, tag); for (const k in attrs) n.setAttribute(k, attrs[k]); return n }

  function drawCard(card) {
    const sec = el('section', 'fc-card')
    sec.append(el('h3', null, card.title))
    if (!card.forecast) { sec.append(el('p', 'stat', T('none'))); return sec }
    const m = chartModel(card, 300, 110, 8), w = cardWords(card, T)
    const s = svg('svg', { viewBox: '0 0 300 110', class: 'fc-svg', role: 'img', 'aria-label': card.title + ': ' + w.next + ', ' + w.range })
    if (m.band) s.append(svg('polygon', { points: m.band, class: 'fc-band' }))
    s.append(svg('polyline', { points: m.line, class: 'fc-line' }))
    s.append(svg('line', { x1: m.bar.x, x2: m.bar.x, y1: m.bar.y1, y2: m.bar.y2, class: 'fc-bar' }))
    s.append(svg('circle', { cx: m.dot.x, cy: m.dot.y, r: 3.5, class: 'fc-dot' }))
    sec.append(s)
    const axis = el('p', 'fc-axis'); axis.append(el('span', null, String(m.from)), el('span', null, String(m.to))); sec.append(axis)
    const big = el('p', 'fc-big', w.next + ' '); big.append(el('span', null, w.range)); sec.append(big)
    sec.append(el('p', 'stat', w.method + '. ' + w.backtest + ' ' + w.skill))
    if (w.narrow) sec.append(el('p', 'fc-warn', w.narrow))
    const d = el('details'); d.append(el('summary', null, T('how')))
    d.append(el('p', 'stat', T('licence') + ': ' + card.licence), el('p', 'stat', T('source') + ': ' + card.citation), el('p', 'stat', T('hash') + ': ' + String(card.forecast.hash).slice(0, 19)))
    sec.append(d)
    return sec
  }

  SOV.openForecasts = () => SOV.panel(T('title'), (body) => {
    body.append(el('p', 'stat', T('sub')))
    ;(data.length ? data : []).forEach((c) => body.append(drawCard(c)))
    if (!data.length) body.append(el('p', 'stat', T('none')))
    body.append(el('p', 'stat', T('foot')))
  }, 'forecasts')
  SOV.forecasts = () => data.slice()
}
