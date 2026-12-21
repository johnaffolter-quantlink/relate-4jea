// The supergraph: one node/edge store that joins the doc, logic, schema, file and function layers.
//
// Everything is data. The static layers (files, functions, schema, queries) come from ontology/supergraph.json, generated from the
// files that own each fact. The doc layer is the live Builder document, so it is rebuilt on every change and the join stays current:
// edit a block and the edges that tie it to a query, its fields, the component that renders it and the files that declare them move
// with it. Pure and Node-testable; no DOM.
const SuperGraph = (() => {
  // Which catalog component renders each Builder block type. Data, so a new block type is one row.
  const TYPE_COMPONENT = { heading: 'Text', text: 'Text', stat: 'Kpis', chart: 'Chart', trend: 'Trend', calendar: 'Calendar', doc: 'Doc', table: 'Table', range: 'Range', filter: 'Select', nav: 'Button', decision: 'Callout' }
  const LAYERS = ['doc', 'logic', 'schema', 'file', 'function', 'domain', 'agent']
  // Edges that mean "depends on": impact follows them backwards, reach follows them forwards.
  const DEPENDS = new Set(['BINDS', 'RENDERS_AS', 'READS', 'RETURNS', 'USES_FIELD', 'USES_STATE', 'DECLARED_IN', 'DEFINES', 'IMPORTS', 'RENDERED_BY', 'HAS_PROP', 'LINKS_TO', 'IN_DOMAIN', 'IMPLEMENTED_IN', 'USES'])

  const stateOf = (p) => (typeof p === 'string' && p[0] === '$' ? p.slice(1) : null)

  // Live doc layer: nodes and edges derived from the Builder document alone.
  function docLayer(doc) {
    const nodes = [], edges = []
    nodes.push({ id: 'doc:builder', layer: 'doc', name: doc.goal || 'Builder document', sub: 'document' })
    const known = new Set()
    for (const pg of doc.pages || []) {
      nodes.push({ id: 'doc:page:' + pg.id, layer: 'doc', name: pg.name, sub: 'page' })
      edges.push({ s: 'doc:builder', d: 'doc:page:' + pg.id, t: 'CONTAINS' })
      for (const b of pg.blocks) {
        const bid = 'doc:block:' + b.id, p = b.props || {}
        nodes.push({ id: bid, layer: 'doc', name: p.title || p.label || p.text || b.type, sub: b.type, page: pg.id })
        edges.push({ s: 'doc:page:' + pg.id, d: bid, t: 'CONTAINS' })
        const comp = TYPE_COMPONENT[b.type]
        if (comp) edges.push({ s: bid, d: 'schema:component:' + comp, t: 'RENDERS_AS' })
        if (b.type === 'filter' || b.type === 'range') {
          const st = p.state
          if (st) { known.add(st); edges.push({ s: bid, d: 'logic:state:' + st, t: 'SETS' }) }
        }
        if (b.type === 'nav' && p.page) edges.push({ s: bid, d: 'doc:page:' + p.page, t: 'LINKS_TO' })
        if (b.src && b.src.id) {
          edges.push({ s: bid, d: 'logic:' + b.src.id, t: 'BINDS' })
          for (const v of Object.values(b.src.params || {})) {
            const st = stateOf(v)
            if (st) { known.add(st); edges.push({ s: bid, d: 'logic:state:' + st, t: 'USES_STATE' }) }
          }
          const sh = b.src.shape || {}
          const cols = [sh.col, sh.x, sh.y, ...(sh.cols || [])].filter(Boolean)
          for (const c of new Set(cols)) edges.push({ s: bid, d: 'schema:field:' + b.src.id + '.' + c, t: 'USES_FIELD' })
        }
      }
    }
    for (const st of known) nodes.push({ id: 'logic:state:' + st, layer: 'logic', name: '$' + st, sub: 'state' })
    return { nodes, edges }
  }

  // Join the static layers with the live doc layer. Edges to a node that does not exist are kept as `dangling` instead of dropped,
  // so a block that binds a query the catalog no longer has shows up as a gap, not as silence.
  function build(stat, doc) {
    const live = doc ? docLayer(doc) : { nodes: [], edges: [] }
    const nodes = new Map()
    for (const n of stat.nodes) nodes.set(n.id, n)
    for (const n of live.nodes) nodes.set(n.id, n)
    const edges = [], dangling = []
    for (const e of [...stat.edges, ...live.edges]) (nodes.has(e.s) && nodes.has(e.d) ? edges : dangling).push(e)
    const out = new Map(), inn = new Map()
    for (const id of nodes.keys()) { out.set(id, []); inn.set(id, []) }
    for (const e of edges) { out.get(e.s).push(e); inn.get(e.d).push(e) }
    return { nodes, edges, dangling, out, inn }
  }

  // Neighbours within `depth` hops, either direction, optionally limited to some layers. Breadth-first, so `hops` is the shortest distance.
  function around(g, id, { depth = 1, layers = null, cap = 200 } = {}) {
    if (!g.nodes.has(id)) return []
    const seen = new Map([[id, 0]]), q = [id], res = []
    while (q.length && res.length < cap) {
      const cur = q.shift(), d = seen.get(cur)
      if (d >= depth) continue
      for (const e of [...g.out.get(cur), ...g.inn.get(cur)]) {
        const nx = e.s === cur ? e.d : e.s
        if (seen.has(nx)) continue
        seen.set(nx, d + 1); q.push(nx)
        const n = g.nodes.get(nx)
        if (!layers || layers.includes(n.layer)) res.push({ ...n, hops: d + 1, via: e.t, dir: e.s === cur ? 'out' : 'in' })
      }
    }
    return res
  }

  // Everything `id` depends on (forward) or that depends on `id` (backward) along dependency edges.
  function closure(g, id, dir) {
    const seen = new Set([id]), q = [id]
    while (q.length) {
      const cur = q.shift()
      for (const e of (dir === 'fwd' ? g.out : g.inn).get(cur) || []) {
        if (!DEPENDS.has(e.t)) continue
        const nx = dir === 'fwd' ? e.d : e.s
        if (!seen.has(nx)) { seen.add(nx); q.push(nx) }
      }
    }
    seen.delete(id)
    return [...seen].map((i) => g.nodes.get(i))
  }
  const reach = (g, id) => closure(g, id, 'fwd')
  const impact = (g, id) => closure(g, id, 'back')

  // Shortest undirected path between two nodes, as node ids; null if they are not joined.
  function path(g, a, b) {
    if (!g.nodes.has(a) || !g.nodes.has(b)) return null
    const prev = new Map([[a, null]]), q = [a]
    while (q.length) {
      const cur = q.shift()
      if (cur === b) { const p = []; for (let x = b; x != null; x = prev.get(x)) p.unshift(x); return p }
      for (const e of [...g.out.get(cur), ...g.inn.get(cur)]) {
        const nx = e.s === cur ? e.d : e.s
        if (!prev.has(nx)) { prev.set(nx, cur); q.push(nx) }
      }
    }
    return null
  }

  const count = (g) => { const c = {}; for (const l of LAYERS) c[l] = 0; for (const n of g.nodes.values()) c[n.layer] = (c[n.layer] || 0) + 1; return c }

  // What a block rests on, in the order a person reads it: the query it binds, the state it follows, the fields it shows, the
  // component that renders it, then the files that declare those. Grouped by layer for the inspector.
  function chain(g, blockId) {
    const id = 'doc:block:' + blockId
    if (!g.nodes.has(id)) return null
    const all = reach(g, id)
    const by = { logic: [], schema: [], file: [], domain: [] }
    for (const n of all) if (by[n.layer]) by[n.layer].push(n)
    const files = by.file.filter((f) => f.path)
    const fns = new Set()
    for (const f of files) for (const e of g.out.get(f.id) || []) if (e.t === 'DEFINES') fns.add(e.d)
    // Who else rests on what this block rests on (same query, state or field), and which controls set the state it follows.
    const users = new Map(), drivers = new Map()
    for (const n of [...by.logic, ...by.schema]) {
      for (const u of impact(g, n.id)) if (u.layer === 'doc' && u.sub !== 'page' && u.id !== id) users.set(u.id, u)
      if (n.sub === 'state') for (const e of g.inn.get(n.id)) if (e.t === 'SETS') drivers.set(e.s, g.nodes.get(e.s))
    }
    return { logic: by.logic, schema: by.schema, domains: by.domain, files, functions: fns.size, users: [...users.values()], drivers: [...drivers.values()], dangling: g.dangling.filter((e) => e.s === id) }
  }

  // Per domain: its declared coverage, the packs and kinds behind it, and which blocks of the document rest on it.
  function domains(g) {
    const res = []
    for (const d of g.nodes.values()) {
      if (d.layer !== 'domain') continue
      const kinds = g.inn.get(d.id).filter((e) => e.t === 'IN_DOMAIN' && g.nodes.get(e.s).sub === 'kind').map((e) => e.s)
      const packs = g.inn.get(d.id).filter((e) => e.t === 'IN_DOMAIN' && g.nodes.get(e.s).sub === 'pack').map((e) => g.nodes.get(e.s))
      const blocks = impact(g, d.id).filter((n) => n.layer === 'doc' && n.sub !== 'page')
      res.push({ id: d.id, name: d.name, coverage: d.coverage, caveat: d.caveat, kinds: kinds.length, packs: packs.length, records: packs.reduce((a, p) => a + (p.nodes || 0), 0), blocks })
    }
    return res
  }

  // Each declared agent with the cost recorded for it (from sovctx.cost), the files it is built from and calls into, and the functions in them.
  function agents(g, cost) {
    const by = new Map(((cost && cost.agents) || []).map((a) => [a.id, a]))
    const res = []
    for (const n of g.nodes.values()) {
      if (n.layer !== 'agent') continue
      const files = g.out.get(n.id).filter((e) => e.t === 'IMPLEMENTED_IN' || e.t === 'USES').map((e) => g.nodes.get(e.d))
      let fns = 0; for (const f of files) for (const e of g.out.get(f.id)) if (e.t === 'DEFINES') fns++
      res.push({ id: n.id.slice(6), name: n.name, role: n.role, files: files.map((f) => f.path), functions: fns, cost: by.get(n.id.slice(6)) || null })
    }
    return res
  }

  return { build, domains, agents, docLayer, around, reach, impact, path, count, chain, TYPE_COMPONENT, LAYERS }
})()
if (typeof module !== 'undefined' && module.exports) module.exports = SuperGraph
