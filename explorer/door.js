/* Front door: a plain question is routed to an intent in the graph, and the answer view is composed from parts
   (ui-catalog components + query templates) instead of jumping to a fixed tab. Reads INTENTS (ontology/intents.json). */
const ROUTER = makeIntentRouter(INTENTS);
const DOOR_STATES = { texas: 'US-TX', colorado: 'US-CO', california: 'US-CA' };
const DOOR_MONTHS = ['january', 'february', 'march', 'april', 'may', 'june', 'july', 'august', 'september', 'october', 'november', 'december'];
let doorLastQuestion = '';

function doorCiteKey(citation) {
  return normCite(citation).replace(/^colorado revised statutes /, 'c r s ').replace(/^colo rev stat /, 'c r s ')
    .replace(/^texas /, 'tex ').replace(/^california /, 'cal ');
}

function doorFindStatute(num, code) {
  const key = doorCiteKey(code + ' § ' + num);
  const ids = new Set();
  for (const n of G.nodes.Statute || []) {
    if ([n.id.replace(/^statute:/, ''), ...(n.aliases || [])].some((a) => doorCiteKey(a) === key)) ids.add(n.id);
  }
  return ids.size === 1 ? [...ids][0] : null;
}

function doorExtract(text) {
  const s = {};
  let m = text.match(/\b((?:statute|opinion):[^\s,?]+(?: [^\s,?]+){0,5})/i);
  if (m) {
    const w = m[1].replace(/[?.,;]+$/, '').split(' ');
    for (let n = w.length; n > 0; n--) {
      const id = w.slice(0, n).join(' ');
      if (Q('MATCH (n {id: $i}) RETURN n.id AS id LIMIT 1', { i: id }).length) {
        s[id.startsWith('opinion:') ? 'opinion' : 'statute'] = id;
        break;
      }
    }
  }
  if (!s.statute) {
    m = text.match(/(C\.?R\.?S\.?|Colorado Revised Statutes|Colo\. Rev\. Stat\.|Tex(?:as|\.)?\s+[A-Za-z&.' ]*?Code|Cal(?:ifornia|\.)?\s+[A-Za-z&.' ]*?Code)\s*(?:§+|sec(?:tion|\.)?)?\s*(\d[\w.\-]*\d)/i);
    if (m) s.statute = doorFindStatute(m[2], m[1]);
  }
  if (!s.opinion) {
    const rep = text.match(/(\d{1,4}\s+(?:S\.W\.(?:2d|3d)?|P\.(?:2d|3d)?|Cal\.(?: ?App\.)?(?: ?\dth)?|F\.(?: ?\dd)?|U\.S\.)\s+\d{1,5})/);
    const cs = text.match(/([A-Z][\w.'&-]*)\s+v\.\s+([A-Z][\w.'&-]*)/);
    const r = rep ? Q('MATCH (o:Opinion) WHERE o.text CONTAINS $t RETURN o.id AS id ORDER BY id LIMIT 3', { t: rep[1] })
      : cs ? Q('MATCH (o:Opinion) WHERE o.text CONTAINS $t AND o.text CONTAINS $opponent RETURN o.id AS id ORDER BY id LIMIT 3', { t: cs[1] + ' v.', opponent: cs[2] }) : [];
    if (r.length === 1) s.opinion = r[0].id;
    else if (r.length > 1) s.candidates = r.length;
  }
  const ld = text.match(new RegExp('\\b(' + DOOR_MONTHS.join('|') + ')\\s+(\\d{1,2}),?\\s+((?:19|20)\\d{2})\\b', 'i'));
  const iso = text.match(/\b(\d{4}-\d{2}-\d{2})\b/);
  const yr = text.match(/\b(?:as of|in|by|on|back in)\s+((?:19|20)\d{2})\b/i);
  if (ld) s.date = ld[3] + '-' + String(DOOR_MONTHS.indexOf(ld[1].toLowerCase()) + 1).padStart(2, '0') + '-' + ld[2].padStart(2, '0');
  else if (iso) s.date = iso[1];
  else if (yr) s.date = yr[1] + '-12-31';
  const low = text.toLowerCase();
  for (const [name, usps] of Object.entries(DOOR_STATES)) {
    if (new RegExp('\\b' + name + '\\b').test(low) || new RegExp('\\b' + usps.slice(3) + '\\b').test(text)) { s.state = usps; break; }
  }
  const dm = low.match(/\b(health|medical|finance|financial|tax|law|legal)\b/);
  s.domain = dm ? ({ health: 'health', medical: 'health', finance: 'finance', financial: 'finance', tax: 'finance' }[dm[1]] || 'law') : 'law';
  return s;
}

function doorRunTemplate(t, vals) {
  let cy = t.cypher;
  const prm = {};
  for (const sl of t.slots) {
    let v = vals[sl.name];
    if (v == null || v === '') v = sl.default != null ? sl.default : null;
    if (cy.includes('{{' + sl.name + '}}')) {
      cy = cy.replace('{{' + sl.name + '}}', sl.type === 'enum' ? (sl.values.includes(v) ? v : sl.values[0]) : String(Math.round(+v || sl.default || 0)));
    } else prm[sl.name] = (sl.type === 'int' || sl.type === 'float') && v != null ? +v : v;
  }
  const t0 = performance.now();
  try { const rows = Q(cy, prm); return { cy, prm, rows, ms: performance.now() - t0 }; }
  catch (error) { error.executedQuery = { cy, params: prm, ms: performance.now() - t0 }; throw error; }
}

function doorPart(part, slots, trace) {
  const wrap = document.createElement('section');
  wrap.className = 'door-part';
  if (part.ui === 'Callout') { wrap.appendChild(uiRender({ type: 'Callout', props: { text: part.text } })); return wrap; }
  if (part.ui === 'Button') {
    const b = document.createElement('button');
    b.className = 'lnk';
    b.type = 'button';
    b.textContent = part.label;
    b.onclick = () => go(part.open, slots.subject || slots.statute || slots.state || undefined);
    wrap.appendChild(b);
    return wrap;
  }
  const t = TPL.find((x) => x.id === part.template);
  if (!t) { wrap.appendChild(uiRender({ type: 'Callout', props: { text: 'Template ' + part.template + ' is not in this build.', tone: 'red' } })); return wrap; }
  const vals = {};
  for (const [k, v] of Object.entries(part.slots || {})) vals[k] = typeof v === 'string' && v[0] === '$' ? slots[v.slice(1)] : v;
  const h = document.createElement('h3');
  h.textContent = part.title || t.title;
  wrap.appendChild(h);
  try {
    const r = doorRunTemplate(t, vals);
    trace.queries.push({ template: t.id, title: part.title || t.title, cy: r.cy, params: r.prm, rows: r.rows, ms: r.ms });
    if (!r.rows.length) wrap.appendChild(uiRender({ type: 'Callout', props: { text: 'No rows. Check this: the graph has nothing on that yet.' } }));
    else {
      const cols = Object.keys(r.rows[0]);
      const scroller = document.createElement('div');
      scroller.className = 'tbl';
      scroller.tabIndex = 0;
      scroller.setAttribute('role', 'region');
      scroller.setAttribute('aria-label', part.title || t.title);
      scroller.appendChild(uiRender({ type: 'Table', props: { columns: cols, rows: r.rows.map((x) => cols.map((c) => (x[c] == null ? '' : typeof x[c] === 'object' ? JSON.stringify(x[c]) : x[c]))) } }));
      wrap.appendChild(scroller);
      const ids = [...new Set([...Object.values(vals), ...r.rows.flatMap((x) => Object.values(x))].filter((x) => typeof x === 'string' && x.includes(':')))].slice(0, 32);
      if (ids.length) {
        const refs = Q('MATCH (n) WHERE n.id IN $ids RETURN n.id AS id, coalesce(n.text, n.name, n.id) AS label ORDER BY id LIMIT 8', { ids });
        if (refs.length) {
          const label = document.createElement('p');
          label.className = 'stat';
          label.textContent = 'Open a source in this graph';
          wrap.appendChild(label);
          const sources = document.createElement('div');
          sources.className = 'door-sources';
          for (const ref of refs) {
            const button = uiRender({ type: 'NodeRef', props: { id: ref.id, label: ref.label } }, { act: (_, p) => go('graph', p.id) });
            button.title = ref.id;
            sources.appendChild(button);
          }
          wrap.appendChild(sources);
        }
      }
    }
    const d = document.createElement('details');
    d.className = 'door-cy';
    d.innerHTML = '<summary>Query used (template ' + esc(t.id) + ', ' + r.ms.toFixed(1) + ' ms)</summary><pre class="cy">' + esc(r.cy) + '\n// ' + esc(JSON.stringify(r.prm)) + '</pre>';
    wrap.appendChild(d);
  } catch (e) {
    trace.queries.push({ template: t.id, title: part.title || t.title, cy: e.executedQuery?.cy || t.cypher, params: e.executedQuery?.params || vals, rows: [], ms: e.executedQuery?.ms || 0, error: e.message });
    wrap.appendChild(uiRender({ type: 'Callout', props: { text: 'Could not run: ' + e.message, tone: 'red' } }));
  }
  return wrap;
}

function doorHtml(value) {
  const labels = ['Changes to a law', 'What depends on it', 'Check a court decision', 'What to review first'];
  return '<form class="door" id="door-f" role="search"><label for="door-q" class="door-l">What would you like to check?</label><div class="door-r"><input id="door-q" type="text" autocomplete="off" placeholder="What changed in C.R.S. 5-12-102?" value="' + esc(value || '') + '"><button class="run" id="door-go" type="submit">Show answer</button></div><div class="door-ex" id="door-ex">' + INTENTS.examples.map((x, i) => '<button type="button" class="chip" data-ex="' + esc(x) + '">' + esc(labels[i] || x) + '</button>').join('') + '</div></form>';
}

function bindDoor(root) {
  const f = root.querySelector('#door-f');
  if (!f) return;
  f.onsubmit = (e) => { e.preventDefault(); const q = root.querySelector('#door-q').value.trim(); if (q) go('answer', q); };
  root.querySelectorAll('[data-ex]').forEach((b) => (b.onclick = () => go('answer', b.dataset.ex)));
}

function renderAnswer(root, q) {
  if (q == null && FLOW.answerNode) { root.appendChild(FLOW.answerNode); return; }
  q = q == null ? doorLastQuestion : String(q).trim();
  doorLastQuestion = q;
  const page = document.createElement('div'); page.className = 'question-page'; root.appendChild(page); root = page;
  FLOW.answerNode = page; FLOW.question = q;
  root.innerHTML = '<div class="apphead"><h2>Ask the graph</h2><p>Start with a question. Follow the evidence, adjust the query or inspect its trace.</p></div>' + doorHtml(q) + '<div id="door-out"></div>';
  bindDoor(root);
  const out = root.querySelector('#door-out');
  if (!q) { out.innerHTML = '<p class="stat">Type a question. The graph picks the view that answers it and shows why.</p>'; return; }
  const t0 = performance.now();
  const slots = doorExtract(q);
  slots.subject = slots.opinion || slots.statute || null;
  const r = ROUTER.route(q, slots);
  const trace = flowRun(q, 'question', r); FLOW.answerRun = trace; FLOW.run = trace; FLOW.full = null;
  out.dataset.intent = r.intent;
  const tRoute = performance.now() - t0;
  const w = r.wiring;
  const head = document.createElement('div');
  head.className = 'door-head';
  head.innerHTML = '<h3>' + esc(r.intent === 'unclear' ? (w ? w.title : 'Say a bit more') : w.title) + '</h3><p class="stat">' + esc(r.intent === 'unclear' ? (r.ask || 'Name a law, a decision or a state, and what you want to know.') : w.body) + '</p>';
  out.appendChild(head);
  if (r.intent === 'unclear' && r.leaning) {
    const p = document.createElement('p');
    p.className = 'stat';
    p.textContent = 'Check this: this looks like "' + (INTENTS.wiring[r.leaning] || {}).title + '". Add what is missing and ask again.';
    out.appendChild(p);
  }
  const t1 = performance.now();
  for (const part of r.compose) out.appendChild(doorPart(part, slots, trace));
  const actions = document.createElement('div'); actions.className = 'answer-actions';
  const traceButton = document.createElement('button'); traceButton.type = 'button'; traceButton.id = 'door-trace'; traceButton.className = 'chip'; traceButton.textContent = 'Trace answer'; traceButton.onclick = () => flowTrace(trace); actions.appendChild(traceButton);
  if (trace.queries.length) { const edit = document.createElement('button'); edit.type = 'button'; edit.id = 'door-edit'; edit.className = 'chip'; edit.textContent = 'Edit query'; edit.onclick = () => flowOpenQuery(trace); actions.appendChild(edit); }
  head.appendChild(actions);
  if (r.intent !== 'out_of_scope' && r.intent !== 'unclear') out.insertAdjacentHTML('beforeend', discHtml(['law', slots.domain]));
  const why = document.createElement('details');
  why.className = 'door-why';
  why.id = 'door-why';
  const found = ['statute', 'opinion', 'date', 'state'].filter((k) => slots[k]).map((k) => k + ' = ' + slots[k]);
  why.innerHTML = '<summary>Why this view</summary><ul><li>Question type: ' + esc(r.leaning || r.intent) + (r.cues.length ? ' (words matched: ' + esc(r.cues.join(', ')) + ')' : '') + (r.rule != null ? ', rule ' + r.rule : '') + '.</li><li>Found in your question: ' + (found.length ? esc(found.join('; ')) : 'nothing the graph knows') + '.</li><li>Answer parts: ' + (r.compose.length ? esc(r.compose.map((p) => p.ui + (p.template ? ' from ' + p.template : p.open ? ' to ' + p.open : '')).join(', ')) : 'none') + '.</li><li>Routed in ' + tRoute.toFixed(1) + ' ms (including the graph lookups), answered in ' + (performance.now() - t1).toFixed(1) + ' ms.</li></ul>';
  out.appendChild(why);
  bindDisc(out);
  history.replaceState(null, '', '#answer');
}
