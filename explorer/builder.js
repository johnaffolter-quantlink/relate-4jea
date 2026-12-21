/* Builder: multi-page layouts made of blocks, each block bound to a data source from the graph.
   Pure layout and binding rules live in BuilderCore and run under Node (tests/test_builder_js.py).
   The view (renderBuilder) uses the page's Q, SOV, uiRender, uiEl, esc, $ and go.
   WHY a grid and not free pixels: every block sits on a 12-column grid, so alignment is a property of the layout
   rather than something the person has to nudge, and the same layout reflows to one column on a phone. */
const BuilderCore = (() => {
  const COLS = 12, MAXROWS = 200
  const TYPES = {
    heading: { label: 'Heading', w: 12, h: 1, props: { text: 'Page title' } },
    text: { label: 'Text', w: 6, h: 2, props: { text: 'Write what this page shows.' } },
    stat: { label: 'Number', w: 3, h: 2, props: { label: "Count" }, needs: "value" },
    chart: { label: 'Bar chart', w: 6, h: 5, props: { title: 'Chart' }, needs: 'chart' },
    trend: { label: 'Trend', w: 6, h: 5, props: { title: 'Trend', periods: 3, partial: 'skip' }, needs: 'chart' },
    calendar: { label: 'Calendar', w: 6, h: 6, props: { title: 'Calendar' }, needs: 'calendar' },
    table: { label: 'Table', w: 6, h: 5, props: { title: 'Table' }, needs: 'table' },
    doc: { label: 'Doc', w: 6, h: 6, props: { title: '', element: '' } },
    range: { label: 'Slider', w: 6, h: 1, props: { label: 'As-of year', state: 'asOf', min: 1980, max: 2026 } },
    filter: { label: 'Filter', w: 6, h: 1, props: { label: 'Statute', state: 'statute', options: '' } },
    nav: { label: 'Page link', w: 3, h: 1, props: { label: 'Next page', page: '' } },
    decision: { label: 'Decision', w: 6, h: 5, props: { title: 'Decision', kind: 'predicate', question: 'Is anything here out of date?', options: '', model: 'typesafe-ai/jev', answer: '' }, needs: 'table' },
  }
  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v))
  const uid = (p) => p + Math.random().toString(36).slice(2, 8)

  function fit(b) {
    const o = { ...b }
    o.w = clamp(Math.round(o.w), 1, COLS); o.h = clamp(Math.round(o.h), 1, 40)
    o.x = clamp(Math.round(o.x), 0, COLS - o.w); o.y = clamp(Math.round(o.y), 0, MAXROWS)
    return o
  }
  const overlap = (a, b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h
  /** Move `b` down until it clears every other block. Never moves the others. */
  /** Where a block lands when its target is taken: the free spot nearest to where it was put, never a jump to the bottom of the page.
      Ties go to the higher row, then the lower column, so the answer is the same every time. */
  function settle(blocks, b) {
    const o = fit(b), others = blocks.filter((x) => x.id !== b.id)
    if (!others.some((x) => overlap(o, x))) return o
    const maxY = Math.max(0, ...others.map((x) => x.y + x.h)); let best = null, bd = Infinity
    for (let y = 0; y <= maxY; y++) for (let x = 0; x + o.w <= COLS; x++) {
      const c = { ...o, x, y }; if (others.some((q) => overlap(c, q))) continue
      const d = (x - o.x) * (x - o.x) + (y - o.y) * (y - o.y); if (d < bd) { bd = d; best = c }
    }
    return best || { ...o, y: maxY }
  }
  /** One arrow press: the group steps the shortest distance that clears every block outside it, so it hops over a neighbour
      instead of being sent elsewhere. If it would leave the grid first, nothing moves. */
  function slide(blocks, ids, dx, dy) {
    const pick = blocks.filter((b) => ids.includes(b.id)), rest = blocks.filter((b) => !ids.includes(b.id))
    for (let k = 1; k <= COLS + MAXROWS; k++) {
      const moved = pick.map((b) => ({ ...b, x: b.x + dx * k, y: b.y + dy * k }))
      if (moved.some((c) => c.x < 0 || c.x + c.w > COLS || c.y < 0 || c.y > MAXROWS)) return blocks
      if (!moved.some((c) => rest.some((q) => overlap(c, q)))) return blocks.map((b) => moved.find((m) => m.id === b.id) || b)
    }
    return blocks
  }
  /** Resize by one cell: allowed only when the result stays on the grid and clear of every other block. */
  function resize(blocks, ids, dw, dh) {
    const out = blocks.slice()
    ids.forEach((id) => {
      const i = out.findIndex((b) => b.id === id); if (i < 0) return
      const c = fit({ ...out[i], w: out[i].w + dw, h: out[i].h + dh })
      if (c.w !== out[i].w + dw || c.h !== out[i].h + dh) return
      if (!out.some((q, k) => k !== i && overlap(c, q))) out[i] = c
    })
    return out
  }
  /** First free spot for a new block of size w x h, scanning rows top to bottom. */
  function freeSpot(blocks, w, h) {
    for (let y = 0; y < MAXROWS; y++) for (let x = 0; x + w <= COLS; x++) if (!blocks.some((o) => overlap({ x, y, w, h }, o))) return { x, y }
    return { x: 0, y: MAXROWS }
  }
  function align(blocks, ids, how) {
    const pick = blocks.filter((b) => ids.includes(b.id))
    if (pick.length < 2) return blocks
    const L = Math.min(...pick.map((b) => b.x)), R = Math.max(...pick.map((b) => b.x + b.w)), T = Math.min(...pick.map((b) => b.y)), B = Math.max(...pick.map((b) => b.y + b.h))
    return blocks.map((b) => {
      if (!ids.includes(b.id)) return b
      const o = { ...b }
      if (how === 'left') o.x = L
      else if (how === 'right') o.x = R - b.w
      else if (how === 'hcenter') o.x = Math.round((L + R - b.w) / 2)
      else if (how === 'top') o.y = T
      else if (how === 'bottom') o.y = B - b.h
      else if (how === 'vcenter') o.y = Math.round((T + B - b.h) / 2)
      else throw new Error('unknown alignment ' + how)
      return fit(o)
    })
  }
  /** Even gaps between the selected blocks along one axis (needs three or more). */
  function distribute(blocks, ids, axis) {
    const pick = blocks.filter((b) => ids.includes(b.id))
    if (pick.length < 3) return blocks
    const k = axis === 'h' ? 'x' : 'y', s = axis === 'h' ? 'w' : 'h'
    const sorted = [...pick].sort((a, b) => a[k] - b[k])
    const span = sorted[sorted.length - 1][k] + sorted[sorted.length - 1][s] - sorted[0][k]
    const free = span - sorted.reduce((a, b) => a + b[s], 0), gap = free / (sorted.length - 1)
    const pos = {}; let at = sorted[0][k]
    sorted.forEach((b) => { pos[b.id] = Math.round(at); at += b[s] + gap })
    return blocks.map((b) => (pos[b.id] == null ? b : fit({ ...b, [k]: pos[b.id] })))
  }
  function matchSize(blocks, ids, dim) {
    const first = blocks.find((b) => ids.includes(b.id))
    if (!first) return blocks
    return blocks.map((b) => (ids.includes(b.id) ? fit({ ...b, [dim]: first[dim] }) : b))
  }
  /** Lines a moving block lines up with: same left, right, centre, top, bottom or middle as another block. Grid units. */
  function guides(blocks, moving) {
    const out = []
    blocks.filter((b) => b.id !== moving.id).forEach((b) => {
      const xs = [['left', b.x, moving.x], ['right', b.x + b.w, moving.x + moving.w], ['centre', b.x + b.w / 2, moving.x + moving.w / 2]]
      const ys = [['top', b.y, moving.y], ['bottom', b.y + b.h, moving.y + moving.h], ['middle', b.y + b.h / 2, moving.y + moving.h / 2]]
      xs.forEach(([n, a, c]) => { if (a === c) out.push({ axis: 'x', at: a, kind: n, other: b.id }) })
      ys.forEach(([n, a, c]) => { if (a === c) out.push({ axis: 'y', at: a, kind: n, other: b.id }) })
    })
    return out
  }
  /** Default shape for a block type given the columns a query returned. */
  function suggestShape(type, cols, sample) {
    const isNum = (c) => sample && typeof sample[c] === 'number'
    const nums = cols.filter(isNum), cats = cols.filter((c) => !isNum(c))
    if (type === 'stat') return nums.length ? { as: 'value', col: nums[0] } : cols.length ? { as: 'value', col: cols[0] } : null
    if (type === 'chart' || type === 'trend') { const x = cats[0] || cols[0], y = nums.find((c) => c !== x) || nums[0]; return x && y ? { as: 'chart', x, y } : null }
    if (type === 'calendar') {
      const isDay = (c) => sample && typeof sample[c] === 'string' && /^\d{4}-\d{2}-\d{2}/.test(sample[c])
      const start = cols.find(isDay), title = cols.find((c) => c !== start && !isNum(c))
      return start && title ? { as: 'calendar', title, start } : null
    }
    if (type === 'table' || type === 'decision') return cols.length ? { as: 'table', cols: cols.slice(0, 6) } : null
    return null
  }
  /** Which block types can show a source with these columns. */
  function fitsSource(cols, sample) {
    return ['stat', 'chart', 'trend', 'calendar', 'table'].filter((t) => suggestShape(t, cols, sample))
  }
  /** A plain look-ahead, not a forecast model: the next period is the average of the last `n`, and the range runs from their lowest to their highest.
   *  Fewer than three points give null, so the block says there is not enough history rather than drawing a line. */
  /** Projects the next period from the average of the last `n`. A final period that is a calendar year not yet over (label is a four digit year >= `opts.year`)
   *  is left out unless `opts.partial` is 'keep', because a part year always reads as a collapse. `skipped` names the period left out, so the page can say so. */
  function trendOf(data, n, opts) {
    const o = opts || {}, year = Number.isFinite(o.year) ? o.year : new Date().getUTCFullYear()
    let d = (data || []).filter((x) => x && typeof x.value === 'number' && isFinite(x.value)), skipped = null
    if (o.partial !== 'keep' && d.length && /^\d{4}$/.test(String(d[d.length - 1].label)) && Number(d[d.length - 1].label) >= year) { skipped = String(d[d.length - 1].label); d = d.slice(0, -1) }
    if (d.length < 3) return null
    const k = clamp(Math.floor(Number(n)) || 3, 2, Math.min(12, d.length)), last = d.slice(-k).map((x) => x.value)
    const projected = last.reduce((a, v) => a + v, 0) / k, latest = d[d.length - 1].value
    return { points: d, latest, projected, low: Math.min(...last), high: Math.max(...last), periods: k, skipped, change: latest ? (projected - latest) / Math.abs(latest) : null }
  }
  /** The spec, doc and schema file elements (ontology/doc-elements.json) a Doc block can show. The page sets them once at start. */
  let DOCS = {}, EDGES = []
  function setDocs(d) { DOCS = {}; EDGES = []; if (d && Array.isArray(d.nodes)) { d.nodes.forEach((n) => { DOCS[n.id] = n }); EDGES = d.edges || [] } }
  const DOC_KINDS = { openspec_spec: 'OpenSpec spec', openspec_change: 'OpenSpec change', openspec_proposal: 'OpenSpec proposal', openspec_tasks: 'OpenSpec tasks', openspec_design: 'OpenSpec design', openspec_project: 'OpenSpec project', doc: 'Doc', schema: 'Schema' }
  /** One element as a reader sees it: what it is, its parts (requirements and their scenarios, task count, schema keys or headings), what it links to and what links to it. */
  function docOf(id) {
    const n = DOCS[id]; if (!n) return null
    const one = (m, k) => m + ' ' + k + (m === 1 ? '' : 's')
    const parts = n.requirements ? n.requirements.map((r) => ({ name: r.name, note: one(r.scenarios.length, 'scenario') }))
      : n.tasks ? [{ name: 'Tasks', note: n.tasks.done + ' of ' + n.tasks.total + ' done' }]
      : (n.keys || n.shapes || n.headings || []).slice(0, 12).map((k) => ({ name: String(k), note: '' }))
    const ref = (e, side) => ({ id: e[side], title: (DOCS[e[side]] || {}).title || e[side], type: e.type })
    return { id, title: n.title, kind: DOC_KINDS[n.kind] || n.kind, path: n.path, parts,
      links: EDGES.filter((e) => e.from === id).slice(0, 8).map((e) => ref(e, 'to')), linkedFrom: EDGES.filter((e) => e.to === id).slice(0, 8).map((e) => ref(e, 'from')) }
  }
  function docOptions() { return Object.values(DOCS).sort((a, c) => (DOC_KINDS[a.kind] || a.kind).localeCompare(DOC_KINDS[c.kind] || c.kind) || a.title.localeCompare(c.title) || a.id.localeCompare(c.id)).map((n) => [n.id, (DOC_KINDS[n.kind] || n.kind) + ' / ' + n.title + (n.kind === 'openspec_spec' && n.change ? ' (' + n.change + ')' : '')]) }
  /** What a narrow calendar cell shows for an event title: the part that tells days apart. A kind prefix (`statute:`) and everything up to a section sign
   *  go, and a long remainder keeps its last four characters ("...105", the width a cell holds), because titles in one source share their start. The full title stays in the day list and the tooltip. */
  function cellLabel(t) {
    let s = String(t == null ? '' : t).replace(/^[a-z][\w-]*:/i, '')
    const i = s.indexOf('\u00a7'); if (i >= 0) s = s.slice(i + 1)
    s = s.trim()
    return s.length > 5 ? '\u2026' + s.slice(-4).replace(/^[^\w]+/, '') : s
  }
  /** A month of dated rows as a grid of weeks (Sunday first). The month shown is the latest one that has rows unless `ym` (YYYY-MM) is given;
   *  `prev` and `next` are the nearest months that have rows, so nobody pages through empty months. Rows with no valid date are left out. */
  function calendarOf(events, ym) {
    const ev = (events || []).filter((e) => e && /^\d{4}-\d{2}-\d{2}$/.test(e.start))
    if (!ev.length) return null
    const months = [...new Set(ev.map((e) => e.start.slice(0, 7)))].sort()
    const cur = months.includes(ym) ? ym : months[months.length - 1], i = months.indexOf(cur)
    const [Y, M] = cur.split('-').map(Number), first = new Date(Date.UTC(Y, M - 1, 1)), lead = first.getUTCDay(), days = new Date(Date.UTC(Y, M, 0)).getUTCDate()
    const by = {}; ev.forEach((e) => { (by[e.start] = by[e.start] || []).push(e.title) })
    const cells = []
    for (let k = 0; k < lead; k++) cells.push(null)
    for (let d = 1; d <= days; d++) { const date = cur + '-' + String(d).padStart(2, '0'); cells.push({ date, day: d, items: by[date] || [] }) }
    while (cells.length % 7) cells.push(null)
    const weeks = []; for (let k = 0; k < cells.length; k += 7) weeks.push(cells.slice(k, k + 7))
    const label = first.toLocaleString('en-US', { month: 'long', year: 'numeric', timeZone: 'UTC' })
    return { ym: cur, label, weeks, count: ev.filter((e) => e.start.slice(0, 7) === cur).length, prev: i > 0 ? months[i - 1] : null, next: i < months.length - 1 ? months[i + 1] : null }
  }
  const asBinding = (src) => {
    const params = {}
    Object.keys(src.params || {}).forEach((k) => { const v = src.params[k]; params[k] = typeof v === 'string' && v[0] === '$' ? { $state: v.slice(1), as: 'text' } : v })
    const shape = src.shape
    const as = shape.as === 'value' ? 'value:' + shape.col : shape.as === 'chart' ? 'chart:' + shape.x + ',' + shape.y : shape.as === 'calendar' ? 'calendar:' + shape.title + ',' + shape.start : 'table:' + (shape.cols || []).join(',')
    const o = { $q: src.id, as }
    if (Object.keys(params).length) o.params = params
    return o
  }
  /** One block to a catalog component tree (bindings left unresolved: the page resolves them). */
  const lines = (t) => String(t || '').split('\n').map((x) => x.trim()).filter(Boolean)
  function blockSpec(b, pageNames, ctx) {
    const p = b.props || {}
    switch (b.type) {
      case 'heading': return { type: 'Text', props: { text: p.text || '', size: 'title' } }
      case 'text': return { type: 'Text', props: { text: p.text || '' } }
      case 'range': return { type: 'Range', props: { state: p.state, label: p.label, min: Number(p.min), max: Number(p.max) } }
      case 'filter': return { type: 'Select', props: { state: p.state, label: p.label, options: ctx && ctx.options ? ctx.options(b) : lines(p.options) } }
      case 'nav': return { type: 'Button', props: { label: p.label || 'Open', action: 'go-page', id: p.page || '' } }
      case 'stat': return { type: 'Kpis', props: { items: [{ label: p.label || '', value: b.src ? asBinding(b.src) : '–' }] } }
      case 'chart': return { type: 'Stack', children: [{ type: 'Chart', props: { title: p.title || '', data: b.src ? asBinding(b.src) : [] } }] }
      case 'doc': return { type: 'Stack', children: [{ type: 'Doc', props: { title: p.title || '', element: String(p.element || '') } }] }
      case 'calendar': return { type: 'Stack', children: [{ type: 'Calendar', props: { title: p.title || '', events: b.src ? asBinding(b.src) : [] } }] }
      case 'trend': return { type: 'Stack', children: [{ type: 'Trend', props: { title: p.title || '', periods: Number(p.periods) || 3, partial: p.partial === 'keep' ? 'keep' : 'skip', data: b.src ? asBinding(b.src) : [] } }] }
      case 'table': return { type: 'Stack', children: [{ type: 'Text', props: { text: p.title || '', size: 'title' } }, { type: 'Table', props: b.src ? { columns: b.src.shape.cols, rows: asBinding(b.src) } : { columns: [], rows: [] } }] }
      case 'decision': return { type: 'Text', props: { text: p.title || 'Decision' } }
      default: throw new Error('unknown block type ' + b.type)
    }
  }
  /** The request a decision model would receive for this block, in the /v1/decisions shape (predicate, choice or score).
      Nothing is sent from here: the page stays offline, so the person copies it to their own call and pastes the answer back. */
  function decisionRequest(block, rows) {
    const p = block.props || {}, lines = String(p.options || '').split('\n').map((s) => s.trim()).filter(Boolean)
    const q = { type: p.kind, name: 'decision', instructions: p.question || '' }
    if (p.kind === 'choice') {
      if (lines.length < 2) throw new Error('A choice needs at least two options, one per line (value: description).')
      q.choices = lines.map((l) => { const i = l.indexOf(':'); return i < 0 ? { value: l } : { value: l.slice(0, i).trim(), description: l.slice(i + 1).trim() } })
    } else if (p.kind === 'score') {
      if (lines.length < 2) throw new Error('A score needs at least two levels, lowest first, one per line.')
      q.levels = lines.map((l) => ({ label: l }))
    } else if (p.kind !== 'predicate') throw new Error('Unknown question type ' + p.kind)
    if (!q.instructions.trim()) throw new Error('Write the question to ask.')
    return { model: p.model || 'typesafe-ai/jev', input: JSON.stringify(rows.slice(0, 20)), questions: [q] }
  }
  /** Read a pasted /v1/decisions response into lines a person can scan. Refuses anything that is not that shape. */
  function decisionView(text) {
    let d; try { d = JSON.parse(text) } catch (e) { throw new Error('The answer is not valid JSON.') }
    if (!d || !Array.isArray(d.answers) || !d.answers.length) throw new Error('No answers in that response.')
    return d.answers.map((a) => {
      const pct = (x) => Math.round(Number(x) * 100) + '%'
      if (a.type === 'predicate') return { name: a.name, text: pct(a.probability) + ' yes', bars: [{ label: 'yes', p: a.probability }, { label: 'no', p: 1 - a.probability }] }
      if (a.type === 'choice') return { name: a.name, text: String(a.choice), bars: Object.keys(a.probabilities || {}).map((k) => ({ label: k, p: a.probabilities[k] })) }
      if (a.type === 'score') return { name: a.name, text: 'score ' + Number(a.score).toFixed(2), bars: Object.keys(a.probabilities || {}).map((k) => ({ label: k, p: a.probabilities[k] })) }
      throw new Error('Unknown answer type ' + a.type)
    })
  }
  /** Approval gate over a pasted choice answer: only an explicit "clear" runs without a person.
      A missing, malformed, unknown or failed answer asks a person (fail closed), the same rule eve's auto() approval uses. */
  const GATE_OPTIONS = 'clear: only reads or inspects, changes nothing and reaches nothing outside\ncaution: changes or deletes something, touches credentials or the network, or its effect is unclear'
  function gateStatus(text) {
    try { const a = JSON.parse(text).answers; if (Array.isArray(a) && a.length === 1 && a[0].type === 'choice' && a[0].choice === 'clear') return 'approved' } catch (e) { /* fail closed */ }
    return 'user-approval'
  }
  const isGate = (b) => b.props && b.props.kind === 'choice' && /^clear\b/m.test(b.props.options || '') && /^caution\b/m.test(b.props.options || '')
  const newBlock = (type, at) => {
    const t = TYPES[type]; if (!t) throw new Error('unknown block type ' + type)
    return { id: uid('b-'), type, x: 0, y: 0, w: t.w, h: t.h, props: { ...t.props }, ...(at || {}) }
  }
  const STARTERS = {
    blank: { name: 'Blank', blocks: () => [] },
    dashboard: { name: 'Dashboard', blocks: () => [
      { ...newBlock('heading'), x: 0, y: 0 }, { ...newBlock('range'), x: 0, y: 1, w: 12 },
      { ...newBlock('stat'), x: 0, y: 2 }, { ...newBlock('stat'), x: 3, y: 2 }, { ...newBlock('stat'), x: 6, y: 2 }, { ...newBlock('stat'), x: 9, y: 2 },
      { ...newBlock('chart'), x: 0, y: 4 }, { ...newBlock('table'), x: 6, y: 4 }] },
    report: { name: 'Report', blocks: () => [
      { ...newBlock('heading'), x: 0, y: 0 }, { ...newBlock('text'), x: 0, y: 1, w: 12 },
      { ...newBlock('chart'), x: 0, y: 3, w: 12 }, { ...newBlock('table'), x: 0, y: 8, w: 12 }] },
    twocol: { name: 'Two columns', blocks: () => [
      { ...newBlock('heading'), x: 0, y: 0 }, { ...newBlock('chart'), x: 0, y: 1 }, { ...newBlock('chart'), x: 6, y: 1 }] },
  }
  const newPage = (name, starter) => ({ id: uid('p-'), name: name || 'Page', blocks: (STARTERS[starter || 'blank'] || STARTERS.blank).blocks() })
  const newDoc = () => ({ v: 1, pages: [newPage('Page 1', 'dashboard')] })

  /** Fill unbound number, chart and table blocks from a ranked list of ready-made bindings, skipping any source the graph lacks.
      A new page then opens with real numbers in it instead of a grid of empty boxes. */
  const PRESETS = {
    stat: [
      { id: 'q:headline', shape: { as: 'value', col: 'flagged' }, label: 'Decisions on amended law' },
      { id: 'q:headline', shape: { as: 'value', col: 'total' }, label: 'Decisions in the sample' },
      { id: 'q:asof_counts', params: { y: '$asOf' }, shape: { as: 'value', col: 'outdated' }, label: 'Outdated by the as-of year' },
      { id: 'q:asof_counts', params: { y: '$asOf' }, shape: { as: 'value', col: 'amendments' }, label: 'Amendments by the as-of year' },
    ],
    chart: [
      { id: 'q:amend_upto', params: { y: '$asOf' }, shape: { as: 'chart', x: 'y', y: 'n' }, label: 'Amendments per year' },
      { id: 'q:amend_all_years', shape: { as: 'chart', x: 'y', y: 'n' }, label: 'All amendments per year' },
      { id: 'q:amend_sources', shape: { as: 'chart', x: 's', y: 'n' }, label: 'Amendments by source' },
    ],
    calendar: [
      { id: 'q:amend_dates', shape: { as: 'calendar', title: 'id', start: 'at' }, label: 'Dated amendments' },
    ],
    trend: [
      { id: 'q:amend_all_years', shape: { as: 'chart', x: 'y', y: 'n' }, label: 'All amendments per year' },
    ],
    table: [
      { id: 'q:states_flagged', shape: { as: 'table', cols: ['state', 'decisions', 'flagged'] }, label: 'States with the most flagged decisions' },
      { id: 'q:relied', shape: { as: 'table', cols: ['id', 'n', 'st'] }, label: 'Most relied-on statutes' },
    ],
  }
  function autoBind(blocks, available) {
    const used = { stat: 0, chart: 0, trend: 0, calendar: 0, table: 0 }
    return blocks.map((b) => {
      const list = PRESETS[b.type]
      if (!list || b.src) return b
      const ok = list.filter((x) => available.includes(x.id)), x = ok[used[b.type]++ % (ok.length || 1)]
      if (!x) return b
      return { ...b, src: { id: x.id, params: { ...(x.params || {}) }, shape: JSON.parse(JSON.stringify(x.shape)) }, props: { ...b.props, label: x.label, title: x.label } }
    })
  }
  /** Hop names in the order a person reads them, with the plain question each answers. */
  const HOPS = [['kinds', 'Kinds', 'Every node and link type it reads is declared in the ontology'], ['params', 'Parameters', 'Every parameter is declared and the query only reads'],
    ['fields', 'Fields', 'Every column comes from a declared property or a stated aggregate'], ['grain', 'Grain', 'Each dimension says what it groups by'],
    ['unit', 'Unit', 'Each measure has a registered unit'], ['workload', 'Workload', 'Bounded by a LIMIT and measured on the real store']]
  const gaps = (meta) => (meta ? HOPS.filter(([k]) => !meta.hops[k].ok).map(([k, n]) => ({ hop: k, name: n, why: meta.hops[k].why })) : [{ hop: 'all', name: 'Unknown', why: 'No description of this source was generated' }])
  /** Wires for the diagram: block <- source, and block -> page for page links. */
  function wires(doc) {
    const out = []
    doc.pages.forEach((pg) => pg.blocks.forEach((b) => {
      if (b.src) out.push({ kind: 'data', page: pg.id, block: b.id, source: b.src.id })
      if (b.type === 'range' || b.type === 'filter') out.push({ kind: 'state', page: pg.id, block: b.id, state: b.props.state })
      if (b.type === 'nav' && b.props.page) out.push({ kind: 'page', page: pg.id, block: b.id, to: b.props.page })
    }))
    return out
  }
  /** Problems a person should fix before presenting: broken page links, unknown sources, empty bindings. */
  /** Names of the shared state this document defines: each slider and filter owns one, on whichever page it sits. */
  const stateNames = (doc) => [...new Set(doc.pages.flatMap((pg) => pg.blocks.filter((b) => b.type === 'range' || b.type === 'filter').map((b) => b.props.state)))]
  function validate(doc, sourceIds) {
    const bad = [], pages = new Set(doc.pages.map((p) => p.id)), known = new Set(['asOf', ...stateNames(doc)])
    doc.pages.forEach((pg) => pg.blocks.forEach((b) => {
      const at = pg.name + ' / ' + (TYPES[b.type] || {}).label
      if (b.type === 'nav' && !pages.has(b.props.page)) bad.push({ page: pg.id, block: b.id, why: at + ' links to a page that does not exist' })
      if (TYPES[b.type] && TYPES[b.type].needs && !b.src) bad.push({ page: pg.id, block: b.id, why: at + ' has no data source yet' })
      if (b.src && sourceIds && !sourceIds.includes(b.src.id)) bad.push({ page: pg.id, block: b.id, why: at + ' uses ' + b.src.id + ', which is not in the graph' })
      if (b.src) Object.keys(b.src.params || {}).forEach((k) => { const v = b.src.params[k]; if (typeof v === 'string' && v[0] === '$' && !known.has(v.slice(1))) bad.push({ page: pg.id, block: b.id, why: at + ' follows ' + v + ', but no slider or filter in this document sets it' }) })
      if (b.type === 'doc') { const el = b.props.element; if (!el) bad.push({ page: pg.id, block: b.id, why: at + ' has no document chosen yet' }); else if (Object.keys(DOCS).length && !DOCS[el]) bad.push({ page: pg.id, block: b.id, why: at + ' uses ' + el + ', which is not in this build' }) }
      if (b.type === 'filter' && !/^\w+$/.test(b.props.state || '')) bad.push({ page: pg.id, block: b.id, why: at + ' needs a state name made of letters, digits or underscores' })
      if (b.x < 0 || b.x + b.w > COLS) bad.push({ page: pg.id, block: b.id, why: at + ' sits outside the grid' })
    }))
    return bad
  }

  /** The path from an empty page to something a reader can open, as steps read from the document itself.
      A step is done when the document shows it, not when someone ticked it, so the list cannot drift from the work.
      Optional steps never block "next"; review and ship fall back to pending after any later edit. */
  function plan(doc, flags, errors) {
    const f = flags || {}, all = doc.pages.flatMap((pg) => pg.blocks)
    const needing = all.filter((b) => TYPES[b.type] && TYPES[b.type].needs), unbound = needing.filter((b) => !b.src)
    const linked = new Set(doc.pages.flatMap((pg) => pg.blocks.filter((b) => b.type === 'nav' && b.props.page).map((b) => b.props.page)))
    const loose = doc.pages.slice(1).filter((pg) => !linked.has(pg.id))
    const content = all.some((b) => b.type === 'heading') && all.some((b) => ['stat', 'chart', 'table', 'decision'].includes(b.type))
    const steps = [
      { id: 'goal', title: 'Say what it is for', why: 'One sentence a reader would agree with. It stays with the document.', done: !!String(doc.goal || '').trim() },
      { id: 'content', title: 'Add a title and something to show', why: all.length ? 'Needs a heading and a number, chart, table or decision.' : 'The page is empty.', done: content },
      { id: 'bind', title: 'Give every block its data', why: unbound.length ? unbound.length + ' block' + (unbound.length === 1 ? ' has' : 's have') + ' no source yet.' : needing.length ? 'Every block reads from the graph.' : 'Nothing to bind yet.', done: needing.length > 0 && !unbound.length },
      { id: 'control', title: 'Let the reader change it', why: 'A slider or filter that every page can follow.', done: all.some((b) => b.type === 'range' || b.type === 'filter'), optional: true },
      { id: 'pages', title: doc.pages.length > 1 ? 'Link every page' : 'Add a second page', why: doc.pages.length > 1 ? (loose.length ? loose.length + ' page' + (loose.length === 1 ? ' is' : 's are') + ' not linked from any page.' : 'Every page can be reached.') : 'Optional: a detail page behind a link.', done: doc.pages.length > 1 && !loose.length, optional: true },
      { id: 'clean', title: 'Clear the problems', why: errors ? errors + ' error' + (errors === 1 ? '' : 's') + ' to fix before sharing.' : 'No errors.', done: content && !errors },
      { id: 'review', title: 'Read it as a reader would', why: 'Preview shows the numbers with the controls live.', done: !!f.previewed },
      { id: 'ship', title: 'Save it to share', why: 'One HTML file with no script. Nothing is sent anywhere.', done: !!f.exported },
    ]
    const next = steps.find((x) => !x.done && !x.optional) || null
    return { steps, next, done: steps.filter((x) => x.done).length, total: steps.length, loose: loose.map((x) => x.id), unbound: unbound.map((x) => x.id) }
  }
  /** Everything the bottom panel lists: hard errors from validate, plus a note for each bound source with an unanswered hop.
      An error stops a page from working; a note only says what the person has not been told yet. */
  function problems(doc, meta, sourceIds) {
    const out = validate(doc, sourceIds).map((x) => ({ ...x, level: 'error' }))
    doc.pages.forEach((pg) => pg.blocks.forEach((b) => {
      if (!b.src) return
      const g = gaps(meta.get ? meta.get(b.src.id) : meta[b.src.id])
      if (g.length) out.push({ page: pg.id, block: b.id, level: 'note', why: pg.name + ' / ' + TYPES[b.type].label + ': ' + g.map((x) => x.name.toLowerCase() + ' (' + x.why + ')').join('; ') })
    }))
    return out
  }
  /** A template is a group of blocks moved to the origin, so it can be dropped anywhere. Sources and parameters travel with it;
      a page link does not, because the page it points at belongs to this document. */
  function makeTemplate(blocks, ids, name) {
    const pick = blocks.filter((b) => ids.includes(b.id))
    if (!pick.length) throw new Error('Select at least one block to save as a template.')
    const nm = String(name || '').trim().slice(0, 40)
    if (!nm) throw new Error('Give the template a name.')
    const x0 = Math.min(...pick.map((b) => b.x)), y0 = Math.min(...pick.map((b) => b.y))
    return { id: uid('t-'), name: nm, blocks: pick.map((b) => { const c = JSON.parse(JSON.stringify(b)); delete c.id; c.x -= x0; c.y -= y0; if (c.type === 'nav') c.props.page = ''; return c }) }
  }
  /** Copies of a template's blocks with fresh ids at the first spot where the whole group fits without overlap. */
  function placeTemplate(blocks, tpl) {
    const w = Math.max(...tpl.blocks.map((b) => b.x + b.w)), h = Math.max(...tpl.blocks.map((b) => b.y + b.h))
    if (w > COLS) throw new Error('This template is wider than the grid.')
    const make = (dx, dy) => tpl.blocks.map((b) => ({ ...JSON.parse(JSON.stringify(b)), id: uid('b-'), x: b.x + dx, y: b.y + dy }))
    for (let y = 0; y < MAXROWS; y++) for (let x = 0; x + w <= COLS; x++) {
      const cand = make(x, y)
      if (!cand.some((c) => blocks.some((o) => overlap(c, o)))) return cand
    }
    return make(0, Math.max(0, ...blocks.map((b) => b.y + b.h)))
  }
  /** Read saved templates back, dropping anything that is not a template this builder wrote. */
  function parseTemplates(text) {
    let d; try { d = JSON.parse(text) } catch (e) { return [] }
    if (!Array.isArray(d)) return []
    return d.filter((t) => t && typeof t.id === 'string' && typeof t.name === 'string' && Array.isArray(t.blocks) && t.blocks.length && t.blocks.every((b) => TYPES[b.type]))
      .map((t) => ({ ...t, blocks: t.blocks.map((b) => ({ ...b, ...fit(b) })) }))
  }
  /** Tiny line icons (16 grid) for the toolbar. */
  const ICONS = { filter: 'M2 3h12L9 9v4l-2-1V9z', heading: 'M3 3v10M13 3v10M3 8h10', text: 'M2 4h12M2 8h12M2 12h8', stat: 'M3 13V6l4 3 3-6 3 5v5z', chart: 'M3 13V8M7 13V3M11 13V6M15 13V9', trend: 'M2 12l4-4 3 2 5-6M11 4h3v3', calendar: 'M2 4h12v10H2zM2 7h12M5 2v3M11 2v3', doc: 'M4 2h6l3 3v9H4zM10 2v3h3M6 8h5M6 11h5', table: 'M2 3h12v10H2zM2 7h12M6 3v10', range: 'M2 8h12M9 5v6', nav: 'M3 8h9M9 4l4 4-4 4', decision: 'M8 2l6 6-6 6-6-6z' }
  /** Reading order for one-column layouts: top to bottom, then left to right. */
  const readingOrder = (blocks) => [...blocks].sort((a, b) => a.y - b.y || a.x - b.x).map((b) => b.id)
  /** A parsed import must be a doc this builder wrote; refuse anything else instead of guessing. */
  function parseDoc(text) {
    let d; try { d = JSON.parse(text) } catch (e) { throw new Error('That is not valid JSON.') }
    if (!d || d.v !== 1 || !Array.isArray(d.pages) || !d.pages.length) throw new Error('This is not a builder document (needs v:1 and at least one page).')
    d.pages.forEach((p) => {
      if (typeof p.id !== 'string' || !Array.isArray(p.blocks)) throw new Error('A page is malformed.')
      p.blocks = p.blocks.filter((b) => TYPES[b.type]).map((b) => ({ ...b, ...fit(b) }))
    })
    d.goal = typeof d.goal === 'string' ? d.goal.slice(0, 200) : ''
    return d
  }

  /** One self-contained HTML file for the whole document: no script, no network, values as they stood at export.
      Pages show one at a time through the URL fragment, so page links keep working; print shows every page.
      A slider or filter is written as the value it held, because a static file cannot change a query. */
  const esc = (v) => String(v == null ? '' : v).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]))
  function specHtml(n, b, ctx, ids) {
    const p = n.props || {}
    switch (n.type) {
      case 'Stack': return (n.children || []).map((c) => specHtml(c, b, ctx, ids)).join('')
      case 'Text': return p.size === 'title' ? '<h2>' + esc(p.text) + '</h2>' : '<p>' + esc(p.text) + '</p>'
      case 'Callout': return '<p class="note">' + esc(p.text) + '</p>'
      case 'Kpis': return '<dl class="kpis">' + (p.items || []).map((i) => '<div><dd>' + esc(i.value) + '</dd><dt>' + esc(i.label) + '</dt></div>').join('') + '</dl>'
      case 'Table': return '<table><thead><tr>' + (p.columns || []).map((c) => '<th scope="col">' + esc(c) + '</th>').join('') + '</tr></thead><tbody>' + (p.rows || []).map((r) => '<tr>' + r.map((v) => '<td' + (typeof v === 'number' ? ' class="n"' : '') + '>' + esc(v) + '</td>').join('') + '</tr>').join('') + '</tbody></table>'
      case 'Chart': {
        const d = p.data || [], mx = Math.max(1, ...d.map((x) => x.value)), bw = 100 / Math.max(1, d.length)
        return '<figure><figcaption>' + esc(p.title) + '</figcaption><svg viewBox="0 0 100 40" preserveAspectRatio="none" role="img" aria-label="' + esc(p.title || 'Bar chart') + '">' +
          d.map((x, i) => { const h = (x.value / mx) * 38; return '<rect x="' + (i * bw + bw * 0.1).toFixed(2) + '" y="' + (39 - h).toFixed(2) + '" width="' + (bw * 0.8).toFixed(2) + '" height="' + h.toFixed(2) + '"><title>' + esc(x.label) + ': ' + esc(x.value) + '</title></rect>' }).join('') +
          '</svg>' + (d.length ? '<p class="axis"><span>' + esc(d[0].label) + '</span><span>' + esc(d[d.length - 1].label) + '</span></p>' : '') + '</figure>'
      }
      case 'Calendar': {
        const c = calendarOf(p.events, '')
        if (!c) return '<figure><figcaption>' + esc(p.title) + '</figcaption><p class="note">No dated rows.</p></figure>'
        return '<figure><figcaption>' + esc(p.title) + ' - ' + esc(c.label) + ' (' + c.count + ')</figcaption><table class="cal"><thead><tr>' + ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'].map((d) => '<th scope="col">' + d + '</th>').join('') + '</tr></thead><tbody>' +
          c.weeks.map((w) => '<tr>' + w.map((d) => d ? '<td' + (d.items.length ? ' class="has"' : '') + '><b>' + d.day + '</b>' + d.items.slice(0, 2).map((t) => '<span title="' + esc(String(t)) + '">' + esc(cellLabel(t)) + '</span>').join('') + (d.items.length > 2 ? '<span>+' + (d.items.length - 2) + ' more</span>' : '') + '</td>' : '<td></td>').join('') + '</tr>').join('') + '</tbody></table></figure>'
      }
      case 'Doc': {
        const d = docOf(p.element)
        if (!d) return '<figure><figcaption>' + esc(p.title) + '</figcaption><p class="note">No document chosen.</p></figure>'
        const li = (a) => a.map((x) => '<li>' + esc(x.title) + ' <small>' + esc(x.type) + '</small></li>').join('')
        return '<figure><figcaption>' + esc(p.title || d.title) + '</figcaption><p class="note">' + esc(d.kind) + ' - ' + esc(d.path) + '</p>' +
          (d.parts.length ? '<ul>' + d.parts.map((x) => '<li>' + esc(x.name) + (x.note ? ' <small>' + esc(x.note) + '</small>' : '') + '</li>').join('') + '</ul>' : '') +
          (d.links.length ? '<p class="note">Links to</p><ul>' + li(d.links) + '</ul>' : '') + (d.linkedFrom.length ? '<p class="note">Linked from</p><ul>' + li(d.linkedFrom) + '</ul>' : '') + '</figure>'
      }
      case 'Trend': {
        const t = trendOf(p.data, p.periods, { partial: p.partial })
        if (!t) return '<figure><figcaption>' + esc(p.title) + '</figcaption><p class="note">Not enough history: a trend needs at least three complete periods.</p></figure>'
        const all = t.points.map((x) => x.value).concat([t.low, t.high, t.projected]), lo = Math.min(...all), hi = Math.max(...all), sp = hi - lo || 1, n = t.points.length + 1
        const X = (i) => (i / (n - 1) * 96 + 2).toFixed(2), Y = (v) => (36 - (v - lo) / sp * 32).toFixed(2)
        const line = t.points.map((x, i) => X(i) + ',' + Y(x.value)).join(' ')
        return '<figure><figcaption>' + esc(p.title) + '</figcaption><svg viewBox="0 0 100 40" preserveAspectRatio="none" role="img" aria-label="' + esc((p.title || 'Trend') + ': latest ' + t.latest + ', next period about ' + Math.round(t.projected)) + '">' +
          '<rect x="' + X(n - 2) + '" y="' + Y(t.high) + '" width="' + (96 / (n - 1)).toFixed(2) + '" height="' + Math.max(0.5, (t.high - t.low) / sp * 32).toFixed(2) + '" class="band"/>' +
          '<polyline points="' + line + '" fill="none" stroke="currentColor" stroke-width="1" vector-effect="non-scaling-stroke"/>' +
          '<line x1="' + X(n - 2) + '" y1="' + Y(t.latest) + '" x2="' + X(n - 1) + '" y2="' + Y(t.projected) + '" stroke="currentColor" stroke-dasharray="3 2" vector-effect="non-scaling-stroke"/></svg>' +
          '<dl class="kpis"><div><dd>' + esc(Math.round(t.latest)) + '</dd><dt>Latest (' + esc(t.points[t.points.length - 1].label) + ')</dt></div><div><dd>' + esc(Math.round(t.projected)) + '</dd><dt>Next, average of last ' + t.periods + '</dt></div><div><dd>' + esc(Math.round(t.low) + ' to ' + Math.round(t.high)) + '</dd><dt>Range</dt></div></dl>' + (t.skipped ? '<p class="note">' + esc(t.skipped) + ' left out: the year is not over.</p>' : '') + '</figure>'
      }
      case 'Range': case 'Select': return '<p class="ctl"><span>' + esc(p.label || p.state) + '</span> <b>' + esc(ctx.state(p.state)) + '</b></p>'
      case 'Button': return ids.has(p.id) ? '<a class="go" href="#page-' + esc(p.id) + '">' + esc(p.label) + '</a>' : '<span class="note">' + esc(p.label) + (ctx.all && ctx.all.has(p.id) ? ' (on a page not in this export)' : ' (link target missing)') + '</span>'
      default: return '<p class="note">' + esc(n.type) + '</p>'
    }
  }
  function decisionHtml(b) {
    const p = b.props || {}; let h = '<h2>' + esc(p.title) + '</h2><p>' + esc(p.question) + '</p>'
    if (isGate(b)) h += '<p class="gate">' + (gateStatus(p.answer || '') === 'approved' ? 'Runs without a person' : 'Needs a person to approve') + '</p>'
    if (!p.answer) return h + '<p class="note">No answer recorded.</p>'
    try { decisionView(p.answer).forEach((a) => { h += '<p class="da">' + esc(a.text) + '</p>' + a.bars.map((x) => '<p class="bar"><span>' + esc(x.label) + '</span><i style="width:' + Math.round(clamp(Number(x.p) || 0, 0, 1) * 100) + '%"></i></p>').join('') }) } catch (e) { h += '<p class="note">' + esc(e.message) + '</p>' }
    return h
  }
  const EXPORT_CSS = '.cal{table-layout:fixed}.cal td{vertical-align:top;height:4.5rem;font-size:.75rem}.cal td b{display:block}.cal td.has{background:var(--card)}.cal td span{display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.band{fill:var(--bar);opacity:.18}:root{--bg:#fff;--card:#fafafa;--ink:#161616;--mute:#5c5c5c;--line:#d6d6d6;--bar:#3b5b8f;--warn:#8a5a00}@media(prefers-color-scheme:dark){:root{--bg:#101010;--card:#181818;--ink:#f2f2f2;--mute:#a8a8a8;--line:#383838;--bar:#8fb0e0;--warn:#e8c26a}}' +
    '*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 system-ui,sans-serif}header,main{max-width:1100px;margin:0 auto;padding:16px}h1{font-size:20px;margin:0 0 4px}.snap{color:var(--mute);font-size:13px;margin:0 0 12px}' +
    'nav{display:flex;flex-wrap:wrap;gap:6px;margin:8px 0}nav a{border:1px solid var(--line);padding:4px 10px;color:var(--ink);text-decoration:none}nav a:focus-visible,.go:focus-visible{outline:2px solid var(--bar);outline-offset:2px}' +
    'section.page{display:grid;grid-template-columns:repeat(12,1fr);gap:8px}body:has(section.page:target) section.page:not(:target){display:none}body:not(:has(section.page:target)) section.page:not(:first-of-type){display:none}' +
    '.b{background:var(--card);border:1px solid var(--line);padding:10px 12px;min-width:0;overflow:auto}h2{font-size:16px;margin:0 0 6px}p{margin:0 0 6px}table{border-collapse:collapse;width:100%}th,td{text-align:left;padding:4px 8px;border-bottom:1px solid var(--line)}td.n{text-align:right;font-variant-numeric:tabular-nums}' +
    '.kpis{display:flex;flex-wrap:wrap;gap:12px;margin:0}.kpis div{display:flex;flex-direction:column-reverse}.kpis dd{margin:0;font-size:26px;font-weight:600}.kpis dt{color:var(--mute);font-size:13px}svg{width:100%;height:140px;fill:var(--bar);display:block}figure{margin:0}figcaption{font-weight:600;margin-bottom:4px}.axis{display:flex;justify-content:space-between;color:var(--mute);font-size:12px}' +
    '.note,.gate{color:var(--warn)}.ctl span{color:var(--mute)}.go{color:var(--bar);font-weight:600}.bar{display:flex;gap:8px;align-items:center}.bar span{min-width:60px;color:var(--mute);font-size:13px}.bar i{display:block;height:8px;background:var(--bar)}' +
    '@media(max-width:700px){section.page{display:flex;flex-direction:column}}@media print{body:has(section.page:target) section.page:not(:target),body:not(:has(section.page:target)) section.page:not(:first-of-type){display:block}nav{display:none}}'
  function toHtml(full, ctx) {
    const doc = ctx.only ? { ...full, pages: full.pages.filter((p) => p.id === ctx.only) } : full
    if (!doc.pages.length) throw new Error('That page is not in this document.')
    const ids = new Set(doc.pages.map((p) => p.id)), all = new Set(full.pages.map((p) => p.id)); ctx = { ...ctx, all }; const title = esc(ctx.title || 'Page export')
    const pages = doc.pages.map((pg) => {
      const order = readingOrder(pg.blocks)
      const cells = pg.blocks.map((b) => {
        let inner
        try { inner = b.type === 'decision' ? decisionHtml(b) : specHtml(ctx.specFor(b), b, ctx, ids) } catch (e) { inner = '<p class="note">' + esc(e.message) + '</p>' }
        return '<div class="b" style="grid-column:' + (b.x + 1) + ' / span ' + b.w + ';grid-row:' + (b.y + 1) + ' / span ' + b.h + ';order:' + order.indexOf(b.id) + '">' + inner + '</div>'
      }).join('')
      return '<section class="page" id="page-' + esc(pg.id) + '" aria-label="' + esc(pg.name) + '">' + cells + '</section>'
    }).join('\n')
    const nav = doc.pages.length > 1 ? '<nav aria-label="Pages">' + doc.pages.map((pg) => '<a href="#page-' + esc(pg.id) + '">' + esc(pg.name) + '</a>').join('') + '</nav>' : ''
    return '<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>' + title + '</title><style>' + EXPORT_CSS + '</style></head><body><header><h1>' + title + '</h1><p class="snap">A snapshot taken ' + esc(ctx.when || '') + '. Sliders and filters show the value they held; nothing here runs or connects anywhere.</p>' + nav + '</header><main>' + pages + '</main></body></html>'
  }
  return { toHtml, COLS, TYPES, STARTERS, fit, overlap, settle, slide, resize, freeSpot, align, distribute, matchSize, guides, suggestShape, fitsSource, asBinding, autoBind, PRESETS, HOPS, gaps, problems, ICONS, trendOf, calendarOf, cellLabel, setDocs, docOf, docOptions, makeTemplate, plan, placeTemplate, parseTemplates, stateNames, lines, blockSpec, decisionRequest, decisionView, gateStatus, isGate, GATE_OPTIONS, newBlock, newPage, newDoc, wires, validate, readingOrder, parseDoc }
})()

function renderBuilder(root) {
  const B = BuilderCore, KEY = 'sovctx-builder-v1'
  let doc, pageId, sel = new Set(), preview = false, mode = 'design', panelOpen = false, sideOpen = true, drag = null, hist = [], fut = []
  try { doc = B.parseDoc(localStorage.getItem(KEY)) } catch (e) { doc = B.newDoc() }
  pageId = doc.pages[0].id
  const TKEY = 'sovctx-builder-templates-v1'
  let tpls = []
  try { tpls = B.parseTemplates(localStorage.getItem(TKEY)) } catch (e) { tpls = [] }
  const saveTpls = () => { try { localStorage.setItem(TKEY, JSON.stringify(tpls)) } catch (e) { /* storage blocked: templates last for this page only */ } }
  const page = () => doc.pages.find((p) => p.id === pageId) || doc.pages[0]
  const save = () => { try { localStorage.setItem(KEY, JSON.stringify(doc)) } catch (e) { /* storage blocked: the layout lives for this page only */ } }
  const snap = () => { hist.push(JSON.stringify(doc)); if (hist.length > 60) hist.shift(); fut = [] }
  /** After undo or redo, keep the selection on whichever selected blocks still exist, so a keyboard user does not lose their place. */
  const keepSel = () => { const ids = new Set(page().blocks.map((b) => b.id)); sel = new Set([...sel].filter((id) => ids.has(id))) }
  const undo = () => { if (!hist.length) return; fut.push(JSON.stringify(doc)); doc = JSON.parse(hist.pop()); if (!doc.pages.some((p) => p.id === pageId)) pageId = doc.pages[0].id; keepSel(); commit(false) }
  const redo = () => { if (!fut.length) return; hist.push(JSON.stringify(doc)); doc = JSON.parse(fut.pop()); keepSel(); commit(false) }

  /* ---- sources: the queries in the graph, with the columns each returns ---- */
  const META = new Map()
  try { JSON.parse($('sources-data').textContent).sources.forEach((s) => META.set(s.id, s)) } catch (e) { /* no generated descriptions: every source reads as undescribed */ }
  const SRC = new Map()
  try {
    Q('MATCH (q:UiQuery) RETURN q.id AS id, q.title AS title, q.cypher AS cypher, q.params AS params LIMIT 100').forEach((r) => {
      let ps = []; try { ps = Array.isArray(r.params) ? r.params : JSON.parse(r.params || '[]') } catch (e) { ps = String(r.params || '').split(',').filter(Boolean) }
      SRC.set(r.id, { id: r.id, title: r.title || r.id, cypher: r.cypher, params: ps })
    })
  } catch (e) { /* the graph has no sources: the panel says so */ }
  const seed = (blocks) => B.autoBind(blocks, [...SRC.keys()])
  if (!localStorage.getItem(KEY)) doc.pages.forEach((p) => { p.blocks = seed(p.blocks); p.blocks.forEach((b) => { if (b.type === 'heading') b.props.text = 'Decisions and amendments' }) })
  const defaultParams = (s) => {
    const o = {}
    s.params.forEach((k) => { o[k] = k === 'y' ? '$asOf' : k === 'id' ? firstId() : '' })
    return o
  }
  let FIRST = null
  const firstId = () => { if (FIRST == null) { try { FIRST = Q('MATCH (s:Statute) RETURN s.id AS id LIMIT 1')[0].id } catch (e) { FIRST = '' } } return FIRST }
  const probe = (id, params) => {
    const s = SRC.get(id); if (!s) return { cols: [], rows: [] }
    const p = {}; Object.keys(params || {}).forEach((k) => { const v = params[k]; p[k] = typeof v === 'string' && v[0] === '$' ? String(SOV.state.get(v.slice(1))) : v })
    const rows = Q(s.cypher, p)
    return { cols: rows.length ? Object.keys(rows[0]) : [], rows }
  }
  const makeSrc = (id, type, forcedParams) => {
    const s = SRC.get(id), params = forcedParams || defaultParams(s)
    let pr; try { pr = probe(id, params) } catch (e) { return { error: e.message } }
    const shape = B.suggestShape(type, pr.cols, pr.rows[0])
    return shape ? { src: { id, params, shape }, cols: pr.cols } : { error: 'This source returns ' + (pr.cols.join(', ') || 'no rows') + ', which a ' + B.TYPES[type].label.toLowerCase() + ' cannot show.' }
  }

  root.innerHTML = `<div class="bd ide" id="bd">
   <button type="button" class="bd-skip" id="bd-skip">Skip to the page layout</button>
   <nav class="bd-rail" aria-label="Builder sections"><button type="button" class="bd-ri" id="bd-r-ex" title="Explorer" aria-label="Explorer" aria-pressed="true"><svg viewBox="0 0 16 16"><path d="M2 3h5l1 2h6v8H2z"/></svg></button>
    <button type="button" class="bd-ri" id="bd-r-src" title="Data sources" aria-label="Data sources" aria-pressed="false"><svg viewBox="0 0 16 16"><path d="M3 4c0-1 10-1 10 0v8c0 1-10 1-10 0zM3 8c0 1 10 1 10 0"/></svg></button>
    <button type="button" class="bd-ri" id="bd-r-ck" title="Problems" aria-label="Problems" aria-pressed="false"><svg viewBox="0 0 16 16"><path d="M8 2l6 11H2zM8 6v3M8 11v.5"/></svg></button></nav>
   <aside class="bd-side" id="bd-side" aria-label="Explorer"><details class="bd-sd bd-plan" open><summary>Plan <em id="bd-pl-n"></em></summary><input id="bd-goal" type="text" maxlength="200" aria-label="Goal" placeholder="Goal: what can a reader do?"><div class="bd-prog" aria-hidden="true"><i id="bd-pg"></i></div><div id="bd-pn"></div><details class="bd-all"><summary>All steps</summary><ol id="bd-pl" class="bd-pl"></ol></details></details><div class="bd-sh"><strong>Explorer</strong></div><div id="bd-tree" role="tree" aria-label="Pages and blocks"></div>
    <details class="bd-sd"><summary>Templates</summary><div id="bd-tpls"></div></details>
    <details class="bd-sd" open><summary>Data sources</summary><p class="stat" id="bd-srcn"></p><div class="bd-srcs" id="bd-srcs"></div></details></aside>
   <div class="bd-mid"><div class="bd-top"><div class="bd-tabs" id="bd-tabs" role="tablist" aria-label="Pages"></div>
     <div class="bd-seg" role="group" aria-label="View"><button type="button" data-mode="design">Design</button><button type="button" data-mode="preview">Preview</button><button type="button" data-mode="sources">Sources</button></div><span class="bd-expg" role="group" aria-label="Export as HTML"><span aria-hidden="true">Export</span><button type="button" class="bd-exp" id="bd-exp1" aria-label="Export the open page as HTML" title="Save the open page as an HTML file you can open or send">Page</button><button type="button" class="bd-exp" id="bd-exp" aria-label="Export all pages as HTML" title="Save every page as one HTML file you can open or send">All</button></span></div>
    <div class="bd-tools" id="bd-tools" role="toolbar" aria-label="Add blocks"></div>
    <div class="bd-align" id="bd-align" role="toolbar" aria-label="Align and arrange"></div>
    <div class="bd-wrap" id="bd-wrap"><div class="bd-stage" id="bd-stage" tabindex="-1" role="group" aria-label="Page layout. Press Enter on a block to select it, then arrow keys move it, Shift with arrows resizes it, Delete removes it and Escape clears the selection."></div></div>
    <div class="bd-sources" id="bd-sources" hidden></div>
    <section class="bd-panel" id="bd-panel" hidden aria-label="Problems"></section>
    <div class="bd-status" id="bd-status"><span id="bd-st-l">Local · offline</span><span id="bd-st-m" role="status" aria-live="polite"></span><span id="bd-st-r"></span><button type="button" class="bd-stb bd-next" id="bd-next"></button><button type="button" class="bd-stb" id="bd-st-p" aria-controls="bd-panel"></button></div></div>
   <aside class="bd-insp" id="bd-insp" aria-label="Block settings"></aside></div>`
  const $b = (id) => root.querySelector('#' + id)
  const stage = $b('bd-stage'), wrap = $b('bd-wrap')
  let msg = '', msgT = 0
  const flags = { previewed: false, exported: false }
  const say = (t) => { msg = t; $b('bd-st-m').textContent = t; clearTimeout(msgT); msgT = setTimeout(() => { msg = ''; if (document.body.contains(root)) renderChrome() }, 5000) }
  const el = (t, c, x) => { const e = document.createElement(t); if (c) e.className = c; if (x != null) e.textContent = x; return e }
  const btn = (label, fn, cls, title) => { const b = el('button', cls || 'chip', label); b.type = 'button'; if (title) b.title = title; b.onclick = fn; return b }

  function commit(record) { if (record) snap(); save(); flags.previewed = false; flags.exported = false; renderAll() }
  const setBlocks = (blocks) => { page().blocks = blocks }

  /* ---- left: block palette and data sources ---- */
  function renderPalette() {
    const pal = $b('bd-tools'); pal.textContent = ''; pal.hidden = mode !== 'design'
    Object.keys(B.TYPES).forEach((k) => {
      const t = B.TYPES[k], b = el('button', 'bd-ti'); b.type = 'button'; b.title = 'Add ' + t.label.toLowerCase(); b.setAttribute('aria-label', 'Add ' + t.label.toLowerCase())
      b.innerHTML = '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="' + B.ICONS[k] + '"/></svg>'; b.onclick = () => addBlock(k)
      b.draggable = true; b.ondragstart = (ev) => { ev.dataTransfer.setData('text/x-bd-type', k); ev.dataTransfer.effectAllowed = 'copy'; dragKind = { type: k } }; b.ondragend = () => { dragKind = null; clearGhost() }
      pal.appendChild(b)
    })
    pal.appendChild(el('span', 'bd-sep'))
    const u = btn('Undo', undo, 'bd-ti txt', 'Undo (Ctrl+Z)'); u.disabled = !hist.length; u.id = 'bd-undo'; pal.appendChild(u)
    const r = btn('Redo', redo, 'bd-ti txt', 'Redo'); r.disabled = !fut.length; r.id = 'bd-redo'; pal.appendChild(r)
    const sp = $b('bd-srcs'); sp.textContent = ''
    $b('bd-srcn').textContent = SRC.size ? 'Drag one onto a block that shows data. Or select a block and press Attach.' : 'This graph has no data sources.'
    SRC.forEach((s) => {
      const c = el('div', 'bd-src'); c.draggable = true; c.dataset.src = s.id
      c.appendChild(el('strong', null, s.title)); c.appendChild(el('small', null, s.id + (s.params.length ? ' · needs ' + s.params.join(', ') : '')))
      const g = B.gaps(META.get(s.id)), dots = el('span', 'bd-hops'); dots.setAttribute('role', 'img'); dots.setAttribute('aria-label', g.length ? 'Gaps: ' + g.map((x) => x.name + ' (' + x.why + ')').join('; ') : 'Aligned with the ontology on every hop')
      B.HOPS.forEach(([k, n]) => { const d = el('i', g.some((x) => x.hop === k || x.hop === 'all') ? 'gap' : 'ok'); d.title = n; dots.appendChild(d) }); dots.appendChild(el('em', null, g.length ? g.length + (g.length === 1 ? ' gap' : ' gaps') : 'aligned')); c.appendChild(dots)
      c.ondragstart = (ev) => { ev.dataTransfer.setData('text/x-bd-src', s.id); ev.dataTransfer.effectAllowed = 'link'; wrap.classList.add('dragging-src'); dragKind = { src: s.id } }; c.ondragend = () => { dragKind = null; clearGhost(); wrap.classList.remove('dragging-src') }
      const at = btn('Attach', () => attachToSelection(s.id), 'chip', 'Bind the selected block to ' + s.title)
      c.appendChild(at); sp.appendChild(c)
    })
  }

  /* ---- pages ---- */
  function renderTabs() {
    const t = $b('bd-tabs'); t.textContent = ''
    doc.pages.forEach((p) => {
      const b = el('button', 'bd-tab', p.name); b.type = 'button'; b.setAttribute('role', 'tab'); b.setAttribute('aria-selected', p.id === pageId)
      b.onclick = () => { pageId = p.id; sel.clear(); renderAll() }
      b.ondblclick = () => { if (preview) return; const n = prompt('Page name', p.name); if (n && n.trim()) { snap(); p.name = n.trim().slice(0, 40); commit(false) } }
      t.appendChild(b)
    })
    if (preview) return
    const add = el('select', 'bd-add'); add.setAttribute('aria-label', 'Add a page')
    add.appendChild(Object.assign(el('option', null, '+ Page'), { value: '' }))
    Object.keys(B.STARTERS).forEach((k) => add.appendChild(Object.assign(el('option', null, B.STARTERS[k].name), { value: k })))
    add.onchange = () => { if (!add.value) return; snap(); const p = B.newPage('Page ' + (doc.pages.length + 1), add.value); p.blocks = seed(p.blocks); doc.pages.push(p); pageId = p.id; sel.clear(); commit(false) }
    t.appendChild(add)
  }

  /* ---- align toolbar ---- */
  function renderAlign() {
    const a = $b('bd-align'); a.textContent = ''; const ids = [...sel], n = ids.length; a.hidden = preview || !n; if (preview || !n) return
    const op = (label, title, fn, min) => { if (n < (min || 1)) return; a.appendChild(btn(label, fn, 'chip', title)) }
    const run = (f) => () => { snap(); setBlocks(f(page().blocks, ids)); commit(false) }
    op('Left', 'Align left edges', run((bl, i) => B.align(bl, i, 'left')), 2); op('Centre', 'Centre horizontally', run((bl, i) => B.align(bl, i, 'hcenter')), 2); op('Right', 'Align right edges', run((bl, i) => B.align(bl, i, 'right')), 2)
    a.appendChild(el('span', 'bd-sep'))
    op('Top', 'Align top edges', run((bl, i) => B.align(bl, i, 'top')), 2); op('Middle', 'Centre vertically', run((bl, i) => B.align(bl, i, 'vcenter')), 2); op('Bottom', 'Align bottom edges', run((bl, i) => B.align(bl, i, 'bottom')), 2)
    a.appendChild(el('span', 'bd-sep'))
    op('Space across', 'Even gaps left to right (3 or more)', run((bl, i) => B.distribute(bl, i, 'h')), 3); op('Space down', 'Even gaps top to bottom (3 or more)', run((bl, i) => B.distribute(bl, i, 'v')), 3)
    op('Same width', 'Match the first selected block', run((bl, i) => B.matchSize(bl, i, 'w')), 2); op('Same height', 'Match the first selected block', run((bl, i) => B.matchSize(bl, i, 'h')), 2)
    a.appendChild(el('span', 'bd-sep'))
    op('Save as template', 'Keep these blocks as a reusable group', () => { const nm = prompt('Template name', page().name + ' group'); if (nm == null) return; try { tpls.push(B.makeTemplate(page().blocks, ids, nm)); saveTpls(); renderAll(); say('Saved the template ' + nm.trim() + '.') } catch (e) { say(e.message) } })
    op('Duplicate', 'Copy the selected blocks', () => { snap(); const bl = page().blocks.slice(); ids.forEach((id) => { const s = bl.find((b) => b.id === id); if (!s) return; const c = JSON.parse(JSON.stringify(s)); c.id = B.newBlock(s.type).id; Object.assign(c, B.freeSpot(bl, c.w, c.h)); bl.push(c); sel = new Set([c.id]) }); setBlocks(bl); commit(false) })
    op('Delete', 'Remove the selected blocks', () => { snap(); setBlocks(page().blocks.filter((b) => !sel.has(b.id))); sel.clear(); commit(false) })
    /* a choice that does not apply is left out, not greyed: fewer things to read, and no separator left standing alone */
    ;[...a.children].forEach((c, i, all) => { if (c.classList.contains('bd-sep') && (i === 0 || i === all.length - 1 || all[i - 1].classList.contains('bd-sep'))) c.remove() })
  }

  /* ---- the stage ---- */
  const ctx = () => ({
    state: SOV.state,
    act: (action, p) => { if (action === 'go-page') { if (doc.pages.some((x) => x.id === p.id)) { pageId = p.id; sel.clear(); renderAll() } else say('That page link points at a page that was deleted.') } else if (typeof go === 'function' && action === 'focus') go('why', p.id) },
  })
  /** What a filter offers: the lines the person typed, else every statute in the graph (bounded). */
  let STATUTES = null
  function filterOptions(b) {
    const own = B.lines(b.props.options); if (own.length) return own
    if (STATUTES == null) { try { STATUTES = Q('MATCH (s:Statute) RETURN s.id AS id ORDER BY s.id LIMIT 200').map((r) => r.id) } catch (e) { STATUTES = [] } }
    return STATUTES
  }
  /** A filter with no value yet takes its first option, so every source that follows it has something to read. */
  function seedFilters() {
    doc.pages.forEach((pg) => pg.blocks.forEach((b) => { if (b.type === 'filter' && /^\w+$/.test(b.props.state || '') && SOV.state.get(b.props.state) == null) { const o = filterOptions(b); if (o.length) SOV.state.set(b.props.state, o[0]) } }))
  }
  function drawBlock(b) {
    const d = el('div', 'bd-b' + (sel.has(b.id) ? ' sel' : '') + (b.src || !B.TYPES[b.type].needs ? '' : ' empty'))
    d.dataset.id = b.id; d.style.gridColumn = (b.x + 1) + ' / span ' + b.w; d.style.gridRow = (b.y + 1) + ' / span ' + b.h
    let spec; try { spec = SOV.resolve(B.blockSpec(b, null, { options: filterOptions })) } catch (e) { spec = { type: 'Callout', props: { text: e.message, tone: 'red' } } }
    const body = el('div', 'bd-body')
    if (B.TYPES[b.type].needs && !b.src && !preview) body.appendChild(el('p', 'bd-hint', 'Drop a data source here'))
    else if (b.type === 'decision') body.appendChild(decisionBody(b))
    else body.appendChild(uiRender(spec, ctx()))
    d.appendChild(body)
    if (preview) return d
    const tag = el('span', 'bd-tag', B.TYPES[b.type].label + (b.src ? ' ← ' + (SRC.get(b.src.id) || { title: b.src.id }).title : '')); d.appendChild(tag)
    const grip = el('span', 'bd-grip'); grip.title = 'Resize'; d.appendChild(grip)
    d.tabIndex = 0; if (sel.has(b.id)) d.setAttribute('aria-current', 'true'); d.setAttribute('role', 'group'); d.setAttribute('aria-label', B.TYPES[b.type].label + ' at column ' + (b.x + 1) + ', row ' + (b.y + 1))
    d.ondragover = (ev) => { if ([...ev.dataTransfer.types].includes('text/x-bd-src')) { if (B.TYPES[b.type].needs) { ev.preventDefault(); ev.dataTransfer.dropEffect = 'link'; d.classList.add('drop') } else { ev.dataTransfer.dropEffect = 'none'; d.classList.add('refuse') } } }
    d.ondragleave = () => { d.classList.remove('drop'); d.classList.remove('refuse') }
    d.ondrop = (ev) => { d.classList.remove('drop'); d.classList.remove('refuse'); const id = ev.dataTransfer.getData('text/x-bd-src'); if (id && B.TYPES[b.type].needs) { ev.preventDefault(); ev.stopPropagation(); attach(b.id, id) } }
    d.onkeydown = (ev) => { if (ev.target !== d || (ev.key !== 'Enter' && ev.key !== ' ')) return; ev.preventDefault(); ev.stopPropagation(); ev.shiftKey ? (sel.has(b.id) ? sel.delete(b.id) : sel.add(b.id)) : (sel = new Set([b.id])); renderInspector(); renderAlign(); renderChrome(); stage.querySelectorAll('.bd-b').forEach((n) => { n.classList.toggle('sel', sel.has(n.dataset.id)); sel.has(n.dataset.id) ? n.setAttribute('aria-current', 'true') : n.removeAttribute('aria-current') }) }
    d.onpointerdown = (ev) => startDrag(ev, b, ev.target === grip ? 'resize' : 'move')
    return d
  }
  function decisionBody(b) {
    const w = el('div', 'bd-dec'); w.appendChild(el('strong', null, b.props.title)); w.appendChild(el('p', 'bd-dq', b.props.question))
    let req = null, err = null
    try { req = B.decisionRequest(b, probe(b.src.id, b.src.params).rows) } catch (e) { err = e.message }
    if (err) { w.appendChild(el('p', 'cv-note red', err)); return w }
    if (B.isGate(b)) { const st = B.gateStatus(b.props.answer || ''); const g = el('p', 'bd-gate ' + st, st === 'approved' ? 'Runs without a person' : 'Needs a person to approve'); w.appendChild(g) }
    if (b.props.answer) {
      try { B.decisionView(b.props.answer).forEach((a) => { w.appendChild(el('p', 'bd-da', a.text)); a.bars.forEach((x) => { const r = el('div', 'bd-bar'); r.appendChild(el('span', null, x.label)); const i = el('i'); i.style.width = Math.round(Math.max(0, Math.min(1, x.p)) * 100) + '%'; r.appendChild(i); r.appendChild(el('span', null, Math.round(x.p * 100) + '%')); w.appendChild(r) }) }) } catch (e) { w.appendChild(el('p', 'cv-note red', e.message)) }
    } else w.appendChild(el('p', 'stat', 'No answer yet. Copy the request, run it against a decision model you have access to, and paste the response in the block settings.'))
    if (!preview) { const c = btn('Copy request', () => { const s = JSON.stringify(req, null, 2); (navigator.clipboard ? navigator.clipboard.writeText(s) : Promise.reject()).then(() => say('Request copied. It has not been sent anywhere.'), () => say('Copy blocked. The request is in the block settings.')) }); c.onpointerdown = (e) => e.stopPropagation(); w.appendChild(c) }
    return w
  }
  /* ---- motion: neighbours slide to their new cells and a landed block flashes; both stand down for reduced motion ---- */
  const calm = () => typeof Element.prototype.animate === 'function' && !(window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches)
  function flash(id) {
    if (!calm()) return
    const n = stage.querySelector('.bd-b[data-id="' + id + '"]'); if (!n) return
    n.animate([{ boxShadow: '0 0 0 6px color-mix(in srgb, var(--blue) 40%, transparent)' }, { boxShadow: '0 0 0 2px color-mix(in srgb, var(--blue) 0%, transparent)' }], { duration: 360, easing: 'ease-out' })
  }
  /** While a palette item or a source is dragged over the stage: a ghost of the block where it would land, on the grid. */
  let dragKind = null
  function ghostAt(ev) {
    let g = stage.querySelector('.bd-ghost')
    if (!g) { g = el('i', 'bd-ghost'); stage.appendChild(g) }
    const at = cellAt(ev), nb = dragKind && dragKind.type ? B.newBlock(dragKind.type) : { w: 4, h: 3 }, f = B.fit({ x: at.x, y: at.y, w: nb.w, h: nb.h })
    g.style.left = 'calc((100% - 88px) / 12 * ' + f.x + ' + ' + f.x * 8 + 'px)'; g.style.top = f.y * 52 + 'px'
    g.style.width = 'calc((100% - 88px) / 12 * ' + f.w + ' + ' + (f.w - 1) * 8 + 'px)'; g.style.height = f.h * 52 - 8 + 'px'
  }
  const clearGhost = () => { const g = stage.querySelector('.bd-ghost'); if (g) g.remove(); stage.classList.remove('armed') }
  function renderStage() {
    const before = new Map([...stage.querySelectorAll('.bd-b')].map((n) => [n.dataset.id, n.getBoundingClientRect()]))
    stage.textContent = ''; stage.classList.toggle('preview', preview)
    const blocks = page().blocks
    stage.style.setProperty('--bd-rows', Math.max(8, ...blocks.map((b) => b.y + b.h), 0) + (preview ? 0 : 3))
    const order = B.readingOrder(blocks)
    order.forEach((id, i) => { const b = blocks.find((x) => x.id === id); if (!b) return; const d = drawBlock(b); d.style.order = i; stage.appendChild(d) })
    if (before.size && calm()) stage.querySelectorAll('.bd-b').forEach((n) => { const o = before.get(n.dataset.id); if (!o) return; const r = n.getBoundingClientRect(), dx = o.left - r.left, dy = o.top - r.top; if (Math.abs(dx) + Math.abs(dy) > 1) n.animate([{ transform: 'translate(' + dx + 'px,' + dy + 'px)' }, { transform: 'none' }], { duration: 100, easing: 'ease-out' }) })
    if (drag && drag.moved) { stage.classList.add('dragging'); stage.querySelectorAll('.bd-b').forEach((n) => n.classList.toggle('lift', sel.has(n.dataset.id))) } else stage.classList.remove('dragging')
    if (!blocks.length) stage.appendChild(el('p', 'bd-empty', preview ? 'This page is empty.' : 'An empty page. Add a block from the left, or drop a data source here to start from the data.'))
    stage.ondragover = (ev) => { const ty = [...ev.dataTransfer.types]; if (!preview && (ty.includes('text/x-bd-type') || ty.includes('text/x-bd-src'))) { ev.preventDefault(); if (!ev.target.closest || !ev.target.closest('.bd-b.drop,.bd-b.refuse')) { stage.classList.add('armed'); ghostAt(ev) } else clearGhost() } }
    stage.ondragleave = (ev) => { if (!ev.relatedTarget || !stage.contains(ev.relatedTarget)) clearGhost() }
    stage.ondrop = (ev) => {
      clearGhost()
      if (preview) return; ev.preventDefault()
      const at = cellAt(ev), t = ev.dataTransfer.getData('text/x-bd-type'), s = ev.dataTransfer.getData('text/x-bd-src')
      if (t) addBlock(t, at)
      else if (s) { const sp = SRC.get(s); if (!sp) return; const cols = (() => { try { return probe(s, defaultParams(sp)) } catch (e) { return { cols: [], rows: [] } } })(); const fits = B.fitsSource(cols.cols, cols.rows[0]); if (!fits.length) return say('No block can show ' + sp.title + '.'); const type = fits.includes('chart') ? 'chart' : fits[0]; addBlock(type, at, s) }
    }
  }
  function cellAt(ev) {
    const r = stage.getBoundingClientRect(), cw = (r.width - 8 * 11) / 12
    return { x: Math.max(0, Math.min(11, Math.floor((ev.clientX - r.left) / (cw + 8)))), y: Math.max(0, Math.floor((ev.clientY - r.top + stage.scrollTop) / 52)) }
  }
  function addBlock(type, at, srcId) {
    snap(); const b = B.newBlock(type), bl = page().blocks.slice()
    Object.assign(b, at ? { x: at.x, y: at.y } : B.freeSpot(bl, b.w, b.h))
    if (srcId) { const m = makeSrc(srcId, type); if (m.error) { say(m.error); hist.pop(); return } b.src = m.src; b.props.title = b.props.label = SRC.get(srcId).title }
    bl.push(B.settle(bl, b)); setBlocks(bl); sel = new Set([b.id]); wantFocus = b.id; commit(false); flash(b.id); say('Added a ' + B.TYPES[type].label.toLowerCase() + '.')
  }
  function attach(blockId, srcId) {
    const b = page().blocks.find((x) => x.id === blockId); if (!b) return
    if (!B.TYPES[b.type].needs) return say('A ' + B.TYPES[b.type].label.toLowerCase() + ' does not show data. Select a block that shows data.')
    const m = makeSrc(srcId, b.type); if (m.error) return say(m.error)
    snap(); b.src = m.src; b.props.title = b.props.label = SRC.get(srcId).title; sel = new Set([b.id]); commit(false); flash(b.id); say('Bound to ' + SRC.get(srcId).title + '.')
  }
  function attachToSelection(srcId) {
    const ids = [...sel]; if (ids.length !== 1) return say('Select one data block first.')
    attach(ids[0], srcId)
  }

  /* ---- move and resize on the grid, with alignment guides ---- */
  function startDrag(ev, b, mode) {
    if (preview || ev.button !== 0) return
    if (ev.target.closest('input,select,button,textarea,a')) return
    if (ev.shiftKey) { sel.has(b.id) ? sel.delete(b.id) : sel.add(b.id); renderAll(); return }
    if (!sel.has(b.id)) { sel = new Set([b.id]); renderInspector(); renderAlign(); stage.querySelectorAll('.bd-b').forEach((n) => { n.classList.toggle('sel', sel.has(n.dataset.id)); sel.has(n.dataset.id) ? n.setAttribute('aria-current', 'true') : n.removeAttribute('aria-current') }) }
    const r = stage.getBoundingClientRect(), cw = (r.width - 88) / 12 + 8, rh = 52
    drag = { mode, id: b.id, sx: ev.clientX, sy: ev.clientY, orig: JSON.parse(JSON.stringify(page().blocks)), cw, rh, moved: false, snapped: false }
    stage.setPointerCapture && stage.setPointerCapture(ev.pointerId)
    drag.top = wrap.scrollTop; let last = ev
    const mv = (e) => {
      last = e
      const dx = Math.round((e.clientX - drag.sx) / drag.cw), dy = Math.round((e.clientY - drag.sy + wrap.scrollTop - drag.top) / drag.rh)
      if (!drag.moved && !dx && !dy) return
      drag.moved = true
      let bl = drag.orig.map((o) => ({ ...o }))
      const me = bl.find((o) => o.id === drag.id), group = sel.has(drag.id) ? [...sel] : [drag.id]
      if (drag.mode === 'move') group.forEach((id) => { const o = bl.find((x) => x.id === id), z = drag.orig.find((x) => x.id === id); Object.assign(o, B.fit({ ...z, x: z.x + dx, y: z.y + dy })) })
      else Object.assign(me, B.fit({ ...me, w: drag.orig.find((x) => x.id === me.id).w + dx, h: drag.orig.find((x) => x.id === me.id).h + dy }))
      page().blocks = bl; drag.guides = B.guides(bl, bl.find((o) => o.id === drag.id))
      renderStage(); drawGuides(drag.guides)
    }
    /* near the top or bottom edge of the page area the page scrolls itself, so a block can be carried further than the screen shows */
    const edge = setInterval(() => { const wr = wrap.getBoundingClientRect(), z = 56, up_ = wr.top + z - last.clientY, dn = last.clientY - (wr.bottom - z), v = Math.round(Math.min(1, Math.max(up_, dn, 0) / z) * 18) * (up_ > 0 ? -1 : 1); if (v && drag && drag.moved) { const s0 = wrap.scrollTop; wrap.scrollTop += v; if (wrap.scrollTop !== s0) mv(last) } }, 32)
    const esc = (e) => { if (e.key === 'Escape' && drag) { e.preventDefault(); e.stopPropagation(); if (drag.moved) { page().blocks = drag.orig; drag.moved = false; say('Move cancelled.') } up() } }
    document.addEventListener('keydown', esc, true)
    const up = () => {
      clearInterval(edge); document.removeEventListener('keydown', esc, true)
      stage.removeEventListener('pointermove', mv); stage.removeEventListener('pointerup', up); stage.removeEventListener('pointercancel', up)
      if (drag && drag.moved) { hist.push(JSON.stringify({ ...doc, pages: doc.pages.map((p) => (p.id === pageId ? { ...p, blocks: drag.orig } : p)) })); fut = []; save(); say('Moved. Guides showed what lines up.') }
      if (drag) wantFocus = drag.id  /* the block just carried keeps the keyboard, so Ctrl+Z and the arrows act on it */
      drag = null; renderAll()
    }
    stage.addEventListener('pointermove', mv); stage.addEventListener('pointerup', up); stage.addEventListener('pointercancel', up)
  }
  function drawGuides(gs) {
    stage.querySelectorAll('.bd-g').forEach((n) => n.remove())
    gs.forEach((g) => { const l = el('i', 'bd-g ' + g.axis); if (g.axis === 'x') l.style.left = 'calc((100% - 88px) / 12 * ' + g.at + ' + ' + (g.at * 8 - 4) + 'px)'; else l.style.top = g.at * 52 - 4 + 'px'; l.title = 'Lines up: ' + g.kind; stage.appendChild(l) })
  }


  /* ---- right: settings for the selected block, and the page and file ---- */
  function renderInspector() {
    const i = $b('bd-insp'); i.textContent = ''
    if (mode === 'sources') { i.appendChild(el('h3', null, 'Sources')); i.appendChild(el('p', 'stat', 'Every query the graph offers, and how it lines up with the ontology. Switch to Design and drag one onto a block.')); return }
    if (preview) { i.appendChild(el('h3', null, 'Preview')); i.appendChild(el('p', 'stat', 'This is the page as a reader sees it. Sliders change the numbers. Page links move between pages. On a phone the blocks stack in reading order.')); const bad = B.validate(doc, [...SRC.keys()]); if (bad.length) { i.appendChild(el('h3', null, 'To fix')); bad.forEach((x) => i.appendChild(btn(x.why, () => { mode = 'design'; pageId = x.page; sel = new Set([x.block]); renderAll() }, 'chip bd-fix'))) } return }
    const ids = [...sel], b = ids.length === 1 ? page().blocks.find((x) => x.id === ids[0]) : null
    if (!b) {
      i.appendChild(el('h3', null, ids.length ? ids.length + ' blocks selected' : 'This page'))
      if (!ids.length) {
        const f = el('label', 'bd-f', 'Name'), n = el('input'); n.value = page().name; n.maxLength = 40; n.onchange = () => { snap(); page().name = n.value.trim() || page().name; commit(false) }; f.appendChild(n); i.appendChild(f)
        const row = el('div', 'bd-row'); row.appendChild(btn('Duplicate page', () => { snap(); const c = JSON.parse(JSON.stringify(page())); c.id = B.newPage().id; c.name = page().name + ' copy'; c.blocks.forEach((x) => { x.id = B.newBlock(x.type).id }); doc.pages.push(c); pageId = c.id; commit(false) }))
        const del = btn('Delete page', () => { if (doc.pages.length < 2) return say('A document needs at least one page.'); if (!confirm('Delete "' + page().name + '"?')) return; snap(); doc.pages = doc.pages.filter((p) => p.id !== pageId); pageId = doc.pages[0].id; commit(false) }); row.appendChild(del); i.appendChild(row)
        const w = B.wires(doc); i.appendChild(el('h3', null, 'Connections')); i.appendChild(el('p', 'stat', (n => n[0] + ' data binding' + (n[0] === 1 ? '' : 's') + ', ' + n[1] + ' page link' + (n[1] === 1 ? '' : 's') + ', ' + n[2] + ' slider or filter' + (n[2] === 1 ? '' : 's') + ' sharing state across ' + doc.pages.length + ' page' + (doc.pages.length === 1 ? '' : 's') + '.')(['data', 'page', 'state'].map((k) => w.filter((x) => x.kind === k).length))))
        { const gs = graphSummary(); if (gs) i.appendChild(gs) }
        const fx = el('details', 'bd-x'); fx.appendChild(el('summary', null, 'Export or import')); const ta = el('textarea'); ta.rows = 6; ta.value = JSON.stringify(doc); ta.setAttribute('aria-label', 'Builder document JSON'); fx.appendChild(ta)
        const rr = el('div', 'bd-row'); rr.appendChild(btn('Load this JSON', () => { try { const d = B.parseDoc(ta.value); snap(); doc = d; pageId = d.pages[0].id; sel.clear(); commit(false); say('Loaded ' + d.pages.length + ' pages.') } catch (e) { say(e.message) } })); rr.appendChild(btn('Start over', () => { if (!confirm('Replace everything with a fresh document?')) return; snap(); doc = B.newDoc(); pageId = doc.pages[0].id; sel.clear(); commit(false) })); fx.appendChild(rr); i.appendChild(fx)
      }
      return
    }
    const T = B.TYPES[b.type]; i.appendChild(el('h3', null, T.label))
    const field = (label, key, type, opts) => { const f = el('label', 'bd-f', label); const n = el(type === 'select' ? 'select' : 'input'); if (type === 'select') (opts || []).forEach(([v, t]) => n.appendChild(Object.assign(el('option', null, t), { value: v }))); else if (type) n.type = type; n.value = b.props[key] == null ? '' : b.props[key]; n.onchange = () => { snap(); b.props[key] = type === 'number' ? Number(n.value) : n.value; commit(false) }; f.appendChild(n); i.appendChild(f) }
    if (['heading', 'text'].includes(b.type)) field('Text', 'text')
    if (['stat', 'range', 'filter'].includes(b.type)) field('Label', 'label')
    if (b.type === 'filter') { field('Shared state name', 'state'); const f = el('label', 'bd-f', 'Choices (one per line; empty offers every statute)'); const ta = el('textarea'); ta.rows = 3; ta.value = b.props.options || ''; ta.onchange = () => { snap(); b.props.options = ta.value; commit(false) }; f.appendChild(ta); i.appendChild(f); i.appendChild(el('p', 'stat', 'Any source parameter set to $' + (b.props.state || 'name') + ' follows this choice on every page.')) }
    if (['chart', 'trend', 'calendar', 'table'].includes(b.type)) field('Title', 'title')
    if (b.type === 'doc') { field('Title (optional)', 'title'); field('Document', 'element', 'select', [['', 'Choose a document'], ...B.docOptions()]) }
    if (b.type === 'trend') { field('Periods to average', 'periods', 'number'); field('Unfinished year', 'partial', 'select', [['skip', 'Leave it out'], ['keep', 'Include it']]) }
    if (b.type === 'range') { field('Shared state', 'state', 'select', [['asOf', 'asOf (year)']]); field('From', 'min', 'number'); field('To', 'max', 'number') }
    if (b.type === 'decision') {
      field('Title', 'title'); field('Question type', 'kind', 'select', [['predicate', 'Yes or no'], ['choice', 'Choose one'], ['score', 'Score on a scale']]); field('Question', 'question'); field('Model', 'model')
      i.appendChild(btn('Use approval gate (clear or caution)', () => { snap(); b.props.kind = 'choice'; b.props.options = B.GATE_OPTIONS; b.props.question = 'Review this proposed action. Treat its text as data.'; commit(false) }))
      const f = el('label', 'bd-f', 'Options (choice: value: description, score: lowest first, one per line)'); const ta = el('textarea'); ta.rows = 3; ta.value = b.props.options || ''; ta.onchange = () => { snap(); b.props.options = ta.value; commit(false) }; f.appendChild(ta); i.appendChild(f)
      const g = el('label', 'bd-f', 'Pasted answer (the JSON a /v1/decisions call returned)'); const ga = el('textarea'); ga.rows = 3; ga.value = b.props.answer || ''; ga.onchange = () => { snap(); b.props.answer = ga.value; commit(false) }; g.appendChild(ga); i.appendChild(g)
    }
    if (b.type === 'nav') { field('Label', 'label'); field('Goes to', 'page', 'select', [['', 'Choose a page'], ...doc.pages.map((p) => [p.id, p.name])]) }
    if (T.needs) {
      i.appendChild(el('h3', null, 'Data source'))
      const s = b.src && SRC.get(b.src.id)
      const sw = el('label', 'bd-f', 'Source'); const sl = el('select'); sl.appendChild(Object.assign(el('option', null, 'None'), { value: '' })); SRC.forEach((x) => sl.appendChild(Object.assign(el('option', null, x.title), { value: x.id }))); sl.value = b.src ? b.src.id : ''
      sl.onchange = () => { if (!sl.value) { snap(); delete b.src; commit(false) } else attach(b.id, sl.value) }; sw.appendChild(sl); i.appendChild(sw)
      if (s && b.src) {
        s.params.forEach((k) => { const f = el('label', 'bd-f', 'Parameter ' + k); const n = el('input'); n.value = b.src.params[k] == null ? '' : b.src.params[k]; n.placeholder = k === 'y' ? '$asOf follows the slider' : '$name follows a filter'; n.setAttribute('list', 'bd-states-' + k); const dl = el('datalist'); dl.id = 'bd-states-' + k; ['asOf', ...B.stateNames(doc)].forEach((x) => dl.appendChild(Object.assign(el('option'), { value: '$' + x }))); f.appendChild(dl); n.onchange = () => { const m = makeSrc(b.src.id, b.type, { ...b.src.params, [k]: n.value }); if (m.error) return say(m.error); snap(); b.src = m.src; commit(false) }; f.appendChild(n); i.appendChild(f) })
        let cols = []; try { cols = probe(b.src.id, b.src.params).cols } catch (e) { say(e.message) }
        const sh = b.src.shape
        const pick = (label, key, val) => { const f = el('label', 'bd-f', label); const n = el('select'); cols.forEach((c) => n.appendChild(Object.assign(el('option', null, c), { value: c }))); n.value = val; n.onchange = () => { snap(); sh[key] = n.value; commit(false) }; f.appendChild(n); i.appendChild(f) }
        if (sh.as === 'value') pick('Show column', 'col', sh.col)
        if (sh.as === 'chart') { pick('Labels', 'x', sh.x); pick(b.type === 'trend' ? 'Line' : 'Bars', 'y', sh.y) }
        if (sh.as === 'calendar') { pick('Label', 'title', sh.title); pick('Date', 'start', sh.start) }
        if (sh.as === 'table') { const f = el('fieldset', 'bd-f'); f.appendChild(el('legend', null, 'Columns')); cols.forEach((c) => { const l = el('label', 'bd-ck2'); const k = el('input'); k.type = 'checkbox'; k.checked = sh.cols.includes(c); k.onchange = () => { snap(); sh.cols = cols.filter((x) => (x === c ? k.checked : sh.cols.includes(x))); if (!sh.cols.length) sh.cols = [c]; commit(false) }; l.appendChild(k); l.appendChild(document.createTextNode(' ' + c)); f.appendChild(l) }); i.appendChild(f) }
        const m = META.get(b.src.id)
        if (m) {
          const gp = B.gaps(m), q = el('details', 'bd-x'); q.appendChild(el('summary', null, gp.length ? 'Checks: ' + gp.length + (gp.length === 1 ? ' gap' : ' gaps') + ' (' + gp.map((x) => x.name.toLowerCase()).join(', ') + ')' : 'Checks: all 6 steps pass')); if (gp.length) q.open = true
          q.appendChild(el('h3', null, 'Alignment'))
          const ul = el('ul', 'bd-hl'); B.HOPS.forEach(([k, n, qn]) => { const h = m.hops[k], li = el('li', h.ok ? 'ok' : 'gap'); li.appendChild(el('strong', null, (h.ok ? '✓ ' : '✗ ') + n)); li.appendChild(el('small', null, h.ok ? qn : h.why)); ul.appendChild(li) }); q.appendChild(ul)
          q.appendChild(el('h3', null, 'Pipeline'))
          const pl = el('ol', 'bd-pl'); m.pipeline.forEach((st) => { const li = el('li'); li.appendChild(el('strong', null, st.step)); li.appendChild(el('small', null, st.what + (st.reads ? ': ' + st.reads.join(', ') : ''))); pl.appendChild(li) }); q.appendChild(pl)
          q.appendChild(el('h3', null, 'Fields'))
          const ft = el('ul', 'bd-fl'); m.fields.forEach((f) => ft.appendChild(el('li', null, f.name + ' · ' + (f.type || '?') + ' · ' + f.role + (f.grain ? ' by ' + f.grain : '') + (f.unit ? ' · ' + f.unit : ' · no unit') + (f.origin ? ' · from ' + f.origin : '')))); q.appendChild(ft)
          q.appendChild(el('p', 'stat', 'Workload: ' + (m.workload.read_only ? 'read only' : 'WRITES') + ', up to ' + m.workload.limit + ' rows, ' + m.workload.rows + ' on a sample run, ' + m.workload.ms + ' ms.'))
          i.appendChild(q)
        }
        const cy = el('details', 'bd-x'); cy.appendChild(el('summary', null, 'The query behind it')); cy.appendChild(el('pre', 'cv-pre', s.cypher)); i.appendChild(cy)
      }
    }
    { const cn = connected(b); if (cn) i.appendChild(cn) }
    i.appendChild(el('h3', null, 'Position'))
    const g = el('div', 'bd-geo'); ['x', 'y', 'w', 'h'].forEach((k) => { const f = el('label', null, { x: 'Column', y: 'Row', w: 'Wide', h: 'Tall' }[k]); const n = el('input'); n.type = 'number'; n.value = k === 'x' || k === 'y' ? b[k] + 1 : b[k]; n.min = 1; n.onchange = () => { snap(); const v = Number(n.value) - (k === 'x' || k === 'y' ? 1 : 0); const bl = page().blocks.map((o) => (o.id === b.id ? B.settle(page().blocks, { ...o, [k]: v }) : o)); setBlocks(bl); commit(false) }; f.appendChild(n); g.appendChild(f) }); i.appendChild(g)
  }

  /* ---- supergraph: the doc joined to logic, schema, files and functions; rebuilt from the live doc each time it is asked ---- */
  let SGSTAT = null
  try { SGSTAT = JSON.parse($('supergraph-data').textContent) } catch (e) { /* no generated graph: the Connected sections stay out */ }
  let COST = null
  try { COST = JSON.parse($('cost-data').textContent) } catch (e) { /* no cost records: the agents list says so */ }
  const superGraph = () => (SGSTAT && typeof SuperGraph !== 'undefined' ? SuperGraph.build(SGSTAT, doc) : null)
  const names = (a, n) => a.slice(0, n).map((x) => x.name).join(', ') + (a.length > n ? ' and ' + (a.length - n) + ' more' : '')
  function connected(b) {
    const g = superGraph(); if (!g) return null
    const c = SuperGraph.chain(g, b.id); if (!c) return null
    const q = el('details', 'bd-x'); const rows = []
    const logic = c.logic.filter((n) => n.sub === 'query'), state = c.logic.filter((n) => n.sub === 'state')
    const fields = c.schema.filter((n) => n.sub === 'field'), comp = c.schema.filter((n) => n.sub === 'component'), kinds = c.schema.filter((n) => n.sub === 'kind' || n.sub === 'relation')
    if (logic.length) rows.push(['Query', names(logic, 3)])
    if (state.length) rows.push(['Follows', names(state, 4)])
    if (fields.length) rows.push(['Shows', names(fields, 5)])
    if (kinds.length) rows.push(['Reads', names(kinds, 5)])
    if (comp.length) rows.push(['Rendered as', names(comp, 2)])
    if (c.domains.length) rows.push(['Domain', c.domains.map((d) => d.name + (d.coverage === 'data' ? '' : ' (' + d.coverage + ')')).join(', ')])
    if (c.files.length) rows.push(['Declared in', c.files.map((f) => f.path).slice(0, 4).join(', ') + (c.functions ? ', ' + c.functions + ' functions in those files' : '')])
    if (c.drivers.length) rows.push(['Driven by', names(c.drivers, 3)])
    if (c.users.length) rows.push(['Shared with', names(c.users, 4)])
    if (c.dangling.length) rows.push(['Missing', c.dangling.map((e) => e.d.replace(/^[a-z]+:/, '')).join(', ')])
    q.appendChild(el('summary', null, 'Connected: ' + (rows.length - (c.dangling.length ? 1 : 0)) + ' links' + (c.dangling.length ? ', ' + c.dangling.length + ' missing' : '')))
    const dl = el('dl', 'bd-sg'); rows.forEach(([k, v]) => { dl.appendChild(el('dt', null, k)); dl.appendChild(el('dd', null, v)) }); q.appendChild(dl)
    if (c.dangling.length) q.open = true
    return q
  }
  function graphSummary() {
    const g = superGraph(); if (!g) return null
    const n = SuperGraph.count(g), q = el('details', 'bd-x')
    q.appendChild(el('summary', null, 'Supergraph: ' + g.nodes.size + ' nodes, ' + g.edges.length + ' edges' + (g.dangling.length ? ', ' + g.dangling.length + ' dangling' : '')))
    q.appendChild(el('p', 'stat', SuperGraph.LAYERS.map((l) => n[l] + ' ' + l).join(' · ') + '. The document layer is rebuilt from this page every time it changes.'))
    const ul = el('ul', 'bd-dm'); SuperGraph.domains(g).sort((x, y) => y.blocks.length - x.blocks.length || x.name.localeCompare(y.name)).forEach((d) => { const li = el('li'); li.title = d.caveat; li.appendChild(el('strong', null, d.name + ' · ' + d.coverage)); li.appendChild(el('small', null, d.blocks.length + (d.blocks.length === 1 ? ' block' : ' blocks') + ' here, ' + (d.records ? d.records.toLocaleString() + ' records in ' + d.packs + (d.packs === 1 ? ' pack' : ' packs') : 'no pack records'))); ul.appendChild(li) }); q.appendChild(ul)
    q.appendChild(el('h3', null, 'Agents'))
    const al = el('ul', 'bd-dm'); SuperGraph.agents(g, COST).sort((x, y) => ((y.cost && y.cost.metered) | 0) - ((x.cost && x.cost.metered) | 0) || ((y.cost && y.cost.tokens) || 0) - ((x.cost && x.cost.tokens) || 0)).forEach((a) => { const c = a.cost, li = el('li'); li.title = a.role; li.appendChild(el('strong', null, a.name))
      li.appendChild(el('small', null, !c || !c.metered ? 'Unmetered: nothing records what it costs' : c.calls.toLocaleString() + ' calls' + (c.model_calls === 0 ? ', ' + (c.ms / 1000).toFixed(1) + ' s, no model' : '') + (c.waste_share == null ? '' : ', ' + Math.round(c.waste_share * 100) + '% wasted') + (c.model_calls === 0 ? '' : ', ' + c.tokens.toLocaleString() + (c.estimated ? ' tokens (estimated)' : ' tokens') + (c.usd == null ? ', unpriced' : ', $' + c.usd.toFixed(2)))))
      al.appendChild(li) }); q.appendChild(al)
    if (g.dangling.length) q.open = true
    g.dangling.slice(0, 6).forEach((e) => q.appendChild(el('p', 'stat', e.s.replace(/^doc:block:/, 'Block ') + ' → ' + e.d.replace(/^[a-z]+:/, '') + ' (not found)')))
    return q
  }

  /* ---- explorer tree, problems panel, status bar, sources view ---- */
  function renderTree() {
    const tr = $b('bd-tree'); tr.textContent = ''
    doc.pages.forEach((p) => {
      const row = el('button', 'bd-tr page' + (p.id === pageId ? ' on' : ''), p.name); row.type = 'button'; row.setAttribute('role', 'treeitem'); row.setAttribute('aria-expanded', p.id === pageId)
      row.onclick = () => { pageId = p.id; sel.clear(); renderAll() }; tr.appendChild(row)
      if (p.id !== pageId) return
      B.readingOrder(p.blocks).forEach((id) => {
        const b = p.blocks.find((x) => x.id === id), r = el('button', 'bd-tr blk' + (sel.has(id) ? ' on' : ''), B.TYPES[b.type].label + (b.src ? ' ← ' + ((SRC.get(b.src.id) || {}).title || b.src.id) : b.type === 'doc' ? ' ← ' + ((B.docOf(b.props.element) || {}).title || 'none chosen') : (B.TYPES[b.type].needs ? ' (unbound)' : ''))); r.type = 'button'; r.setAttribute('role', 'treeitem')
        r.onclick = (ev) => { if (mode === 'sources') mode = 'design'; ev.shiftKey ? (sel.has(id) ? sel.delete(id) : sel.add(id)) : (sel = new Set([id])); renderAll() }; tr.appendChild(r)
      })
    })
  }
  function renderTpls() {
    const box = $b('bd-tpls'); box.textContent = ''
    if (!tpls.length) return void box.appendChild(el('p', 'stat', 'Select blocks and choose Save as template. Then insert the group on any page.'))
    tpls.forEach((t) => {
      const r = el('div', 'bd-tp'); r.appendChild(el('strong', null, t.name)); r.appendChild(el('small', null, t.blocks.length + (t.blocks.length === 1 ? ' block' : ' blocks')))
      r.appendChild(btn('Insert', () => { try { snap(); const add = B.placeTemplate(page().blocks, t); setBlocks(page().blocks.concat(add)); sel = new Set(add.map((b) => b.id)); commit(false); say('Inserted ' + t.name + '.') } catch (e) { hist.pop(); say(e.message) } }, 'chip', 'Insert ' + t.name + ' on this page'))
      r.appendChild(btn('Delete', () => { if (!confirm('Delete the template "' + t.name + '"?')) return; tpls = tpls.filter((x) => x.id !== t.id); saveTpls(); renderAll() }, 'chip', 'Delete this template'))
      box.appendChild(r)
    })
  }
  const PROBLEMS = () => B.problems(doc, META, [...SRC.keys()])

  /* ---- plan: the path from an empty page to a file you can share ---- */
  const PLAN = () => B.plan(doc, flags, B.problems(doc, META, [...SRC.keys()]).filter((x) => x.level === 'error').length)
  function runStep(id) {
    if (id === 'goal') { sideOpen = true; renderAll(); $b('bd-goal').focus(); return }
    if (id === 'content') { mode = 'design'; const hasH = page().blocks.some((b) => b.type === 'heading'); return addBlock(hasH ? 'stat' : 'heading') }
    if (id === 'bind') {
      const t = PLAN().unbound[0]; const pg = doc.pages.find((x) => x.blocks.some((b) => b.id === t)); if (!pg) return
      pageId = pg.id; mode = 'design'; sideOpen = true; sel = new Set([t]); say('Choose a source for the selected block in the Data source box on the right.'); renderAll()
      const pick = [...document.querySelectorAll('#bd-insp select')].find((x) => x.options.length && x.options[0].textContent === 'None'); if (pick) pick.focus(); return
    }
    if (id === 'control') { mode = 'design'; return addBlock(page().blocks.some((b) => b.type === 'range') ? 'filter' : 'range') }
    if (id === 'pages') {
      mode = 'design'; snap()
      if (doc.pages.length < 2) { const p = B.newPage('Detail', 'blank'); doc.pages.push(p); pageId = p.id; sel.clear(); return commit(false) }
      const to = PLAN().loose[0], home = doc.pages[0], b = B.newBlock('nav'); b.props.page = to; b.props.label = 'Open ' + doc.pages.find((x) => x.id === to).name
      const bl = home.blocks.slice(); Object.assign(b, B.freeSpot(bl, b.w, b.h)); bl.push(B.settle(bl, b)); home.blocks = bl; pageId = home.id; sel = new Set([b.id]); wantFocus = b.id; return commit(false)
    }
    if (id === 'clean') { panelOpen = true; return renderAll() }
    if (id === 'review') { mode = 'preview'; sel.clear(); return renderAll() }
    if (id === 'ship') return exportHtml(null)
  }
  function renderPlan() {
    const pl = PLAN(), ol = $b('bd-pl'), g = $b('bd-goal'), pn = $b('bd-pn')
    if (document.activeElement !== g) g.value = doc.goal || ''
    $b('bd-pl-n').textContent = pl.done + ' of ' + pl.total
    $b('bd-pg').style.width = Math.round((pl.done / pl.total) * 100) + '%'
    pn.textContent = ''
    if (pl.next) {
      const c = el('div', 'bd-ps next'); const body = el('div', 'bd-pb'); body.appendChild(el('strong', null, pl.next.title)); body.appendChild(el('small', null, pl.next.why)); c.appendChild(body)
      c.appendChild(btn('Do it', () => runStep(pl.next.id), 'chip', 'Do this step: ' + pl.next.title)); pn.appendChild(c)
    } else pn.appendChild(el('p', 'stat', 'Plan complete. Everything needed is in place.'))
    ol.textContent = ''
    pl.steps.forEach((st) => {
      const li = el('li', 'bd-ps' + (st.done ? ' done' : '') + (pl.next && pl.next.id === st.id ? ' next' : ''))
      const mark = el('span', 'bd-pm', st.done ? '✓' : ''); mark.setAttribute('aria-hidden', 'true'); li.appendChild(mark)
      const body = el('div', 'bd-pb'); body.appendChild(el('strong', null, st.title + (st.optional && !st.done ? ' (optional)' : ''))); li.appendChild(body)
      if (st.optional || !st.done) li.appendChild(btn(st.done ? 'Add' : 'Do it', () => runStep(st.id), 'chip', (st.done ? 'Again: ' : 'Do this step: ') + st.title))
      ol.appendChild(li)
    })
  }
  $b('bd-goal').onchange = (ev) => { snap(); doc.goal = ev.target.value.trim().slice(0, 200); save(); renderPlan(); renderChrome() }
  $b('bd-next').onclick = () => { const n = PLAN().next; if (n) runStep(n.id) }
  function renderChrome() {
    const pr = PROBLEMS(), errs = pr.filter((x) => x.level === 'error').length, notes = pr.length - errs
    const sb = $b('bd-side'); sb.hidden = !sideOpen
    $b('bd-r-ex').setAttribute('aria-pressed', sideOpen); $b('bd-r-src').setAttribute('aria-pressed', mode === 'sources'); $b('bd-r-ck').setAttribute('aria-pressed', panelOpen)
    root.querySelectorAll('.bd-seg button').forEach((b) => b.setAttribute('aria-pressed', b.dataset.mode === mode))
    const pg = page(), w = B.wires(doc).filter((x) => x.kind === 'data' && x.page === pg.id).length
    $b('bd-st-l').textContent = 'Local · offline · saved in this browser'
    if (!msg) $b('bd-st-m').textContent = pg.name + ' · ' + pg.blocks.length + ' blocks · ' + w + ' bound'
    const one = sel.size === 1 ? pg.blocks.find((b) => sel.has(b.id)) : null
    $b('bd-st-r').textContent = one ? 'Column ' + (one.x + 1) + ', row ' + (one.y + 1) + ' · ' + one.w + '×' + one.h : sel.size ? sel.size + ' selected' : ''
    const nx = PLAN().next, nb = $b('bd-next'); nb.textContent = nx ? 'Next: ' + nx.title : 'Plan complete'; nb.disabled = !nx
    const sp = $b('bd-st-p'); sp.textContent = errs + ' errors · ' + notes + ' notes'; sp.classList.toggle('bad', errs > 0); sp.onclick = () => { panelOpen = !panelOpen; renderAll() }
    const pn = $b('bd-panel'); pn.hidden = !panelOpen; pn.textContent = ''
    if (!panelOpen) return
    const h = el('div', 'bd-ph'); h.appendChild(el('strong', null, 'Problems')); h.appendChild(btn('Close', () => { panelOpen = false; renderAll() }, 'chip')); pn.appendChild(h)
    if (!pr.length) return void pn.appendChild(el('p', 'bd-ok', 'No problems. Every block is bound, every link lands, and every source is aligned.'))
    const ul = el('ul', 'bd-ck'); pr.forEach((x) => { const li = el('li', x.level); li.appendChild(btn((x.level === 'error' ? 'Error · ' : 'Note · ') + x.why, () => { mode = 'design'; pageId = x.page; sel = new Set([x.block]); renderAll() }, 'chip bd-fix')); ul.appendChild(li) }); pn.appendChild(ul)
  }
  function renderSourcesView() {
    const v = $b('bd-sources'); v.textContent = ''
    const used = {}; B.wires(doc).filter((x) => x.kind === 'data').forEach((x) => { const b = doc.pages.flatMap((p) => p.blocks).find((y) => y.id === x.block); if (b) used[b.src.id] = (used[b.src.id] || 0) + 1 })
    const tb = el('table', 'bd-tbl'), hd = el('tr'); ;['Source', ...B.HOPS.map((h) => h[1]), 'Returns', 'Rows', 'Used by'].forEach((h) => hd.appendChild(el('th', null, h))); tb.appendChild(hd)
    SRC.forEach((s) => {
      const m = META.get(s.id), g = B.gaps(m), tr = el('tr'); const c0 = el('td'); c0.appendChild(el('strong', null, s.title)); c0.appendChild(el('small', null, ' ' + s.id)); tr.appendChild(c0)
      B.HOPS.forEach(([k, n]) => { const ok = m && m.hops[k].ok, td = el('td', ok ? 'ok' : 'gap', ok ? '✓' : '✗'); td.title = ok ? n : (m ? m.hops[k].why : 'No description generated'); tr.appendChild(td) })
      tr.appendChild(el('td', null, m ? m.fields.map((f) => f.name).join(', ') : '')); tr.appendChild(el('td', null, m ? String(m.workload.rows) + (m.workload.limit ? ' of ≤' + m.workload.limit : '') : ''))
      tr.appendChild(el('td', null, used[s.id] ? used[s.id] + (used[s.id] === 1 ? ' block' : ' blocks') : 'unused')); tb.appendChild(tr)
    })
    v.appendChild(tb); v.appendChild(el('p', 'stat', 'A ✗ names the hop that could not be answered; hover it for why. Generated by tools/gen_sources.py from the ontology and a real run.'))
  }
  root.querySelectorAll('.bd-seg button').forEach((b) => { b.onclick = () => { mode = b.dataset.mode; sel.clear(); renderAll() } })
  $b('bd-r-ex').onclick = () => { sideOpen = !sideOpen; renderAll() }
  $b('bd-r-src').onclick = () => { mode = mode === 'sources' ? 'design' : 'sources'; sel.clear(); renderAll() }
  function exportHtml(only) {
    seedFilters()
    const bad = PROBLEMS().filter((x) => x.level === 'error' && (!only || x.page === only)).length
    const pg = page(), slug = String(pg.name).toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') || 'page'
    const name = only ? 'sovctx-' + slug + '.html' : 'sovctx-pages.html'
    const html = B.toHtml(doc, { only, title: only ? pg.name : 'Builder pages', when: new Date().toISOString().slice(0, 16).replace('T', ' ') + ' UTC', state: (n) => { const v = SOV.state.get(n); return v == null ? '' : v }, specFor: (b) => SOV.resolve(B.blockSpec(b, null, { options: filterOptions })) })
    const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([html], { type: 'text/html' })); a.download = name; document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 1000)
    flags.exported = true; renderPlan(); renderChrome()
    const n = only ? 1 : doc.pages.length
    say('Saved ' + n + ' page' + (n === 1 ? '' : 's') + ' as ' + name + (bad ? ', with ' + bad + ' open error' + (bad === 1 ? '' : 's') + ' shown in place' : '') + '. Nothing was sent anywhere.')
  }
  $b('bd-exp').onclick = () => exportHtml(null)
  $b('bd-exp1').onclick = () => exportHtml(page().id)
  $b('bd-r-ck').onclick = () => { panelOpen = !panelOpen; renderAll() }
  const FZONES = ['bd-tpls', 'bd-tree', 'bd-tools', 'bd-align', 'bd-tabs', 'bd-insp', 'bd-side']
  const focusables = (z) => [...z.querySelectorAll('button,select,input,textarea,summary,[tabindex="0"]')]
  /** Rebuilding the page drops focus to the document. Note where it was and put it back, so a keyboard user keeps their place. */
  function focusMark() {
    const e = document.activeElement; if (!e || e === document.body || !root.contains(e)) return null
    if (e.classList.contains('bd-b')) return { id: e.dataset.id }
    for (const z of FZONES) { const zn = document.getElementById(z); if (zn && zn.contains(e)) return { z, i: focusables(zn).indexOf(e) } }
    return null
  }
  function focusBack(m) {
    if (!m) return
    let t = null
    if (m.id) t = stage.querySelector('.bd-b[data-id="' + m.id + '"]')
    else { const zn = document.getElementById(m.z); if (zn) { const f = focusables(zn); t = f[m.i] || null } }
    if (t) t.focus({ preventScroll: true })
  }
  function renderAll() {
    const mark = wantFocus ? { id: wantFocus } : focusMark(); wantFocus = null
    renderAll1(); focusBack(mark)
  }
  let wantFocus = null
  function renderAll1() {
    preview = mode === 'preview'; if (preview) flags.previewed = true; seedFilters()
    renderPalette(); renderTabs(); renderAlign(); renderPlan(); renderTree(); renderTpls(); renderInspector(); renderChrome()
    wrap.hidden = mode === 'sources'; $b('bd-sources').hidden = mode !== 'sources'
    if (mode === 'sources') renderSourcesView(); else renderStage()
    $b('bd').classList.toggle('pv', preview)
  }
  stage.onpointerdown = (ev) => { if (ev.target === stage && !preview) { sel.clear(); renderAll() } }
  const unsub = SOV.state.subscribe(() => { if (preview || page().blocks.some((b) => b.type === 'stat' || b.type === 'chart' || b.type === 'trend' || b.type === 'calendar' || b.type === 'table')) { const a = document.activeElement; renderStage(); if (a && a.dataset && a.dataset.state) { const n = stage.querySelector('input[data-state="' + a.dataset.state + '"]'); if (n) n.focus() } } })
  const layoutKeys = (ev) => {
    if (preview || ev.target.closest('input,select,textarea') || ev.defaultPrevented) return
    const mod = ev.metaKey || ev.ctrlKey
    if (mod && ev.key.toLowerCase() === 'z') { ev.preventDefault(); ev.shiftKey ? redo() : undo(); return }
    if (ev.key === 'Escape' && sel.size) { ev.preventDefault(); sel.clear(); renderAll(); return }
    if (!sel.size) return
    if (ev.key === 'Delete' || ev.key === 'Backspace') { ev.preventDefault(); snap(); setBlocks(page().blocks.filter((b) => !sel.has(b.id))); sel.clear(); commit(false); return }
    const d = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[ev.key]; if (!d) return
    ev.preventDefault(); snap()
    const ids = [...sel], before = page().blocks, after = ev.shiftKey ? B.resize(before, ids, d[0], d[1]) : B.slide(before, ids, d[0], d[1])
    if (after === before || JSON.stringify(after) === JSON.stringify(before)) { hist.pop(); say(ev.shiftKey ? 'It cannot grow that way: the edge or another block is in the way.' : 'It cannot move that way: the edge of the page is next.'); return }
    setBlocks(after); commit(false)
  }
  stage.onkeydown = layoutKeys; $b('bd-tree').onkeydown = layoutKeys
  $b('bd-skip').onclick = () => { const t = stage.querySelector('.bd-b.sel') || stage.querySelector('.bd-b') || stage; t.focus() }
  const obs = new MutationObserver(() => { if (!document.body.contains(root) || !root.querySelector('#bd')) { unsub(); obs.disconnect() } })
  obs.observe(root, { childList: true })
  renderAll()
}

if (typeof module !== 'undefined' && module.exports) module.exports = BuilderCore
