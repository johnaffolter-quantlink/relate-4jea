/* One question workspace. Browser runs and native checks are distinct executions. */
const FLOW = { question: '', answerNode: null, answerRun: null, run: null, query: null, full: null };
const TRACE_EXAMPLE = __TRACE_EXAMPLE__;
let flowSeq = 0, flowRequest = 0;
function flowRun(question, kind, route = null) {
  return { schema: 'sovctx-browser-trace/0.1', id: 'browser:' + (++flowSeq), question, kind, route,
    at: new Date().toISOString(), asOf: ASOF, queries: [] };
}
function flowTrace(run) { if (FLOW.run !== run) FLOW.full = null; FLOW.run = run; go('trace'); }
function flowRows(n) { return n + (n === 1 ? ' row' : ' rows'); }
function flowContext() {
  return FLOW.question ? '<p class="question-context"><span>Question</span> ' + esc(FLOW.question) + '</p>' : '';
}
function flowEndpoint(url) { try { const u = new URL(url); u.username = ''; u.password = ''; u.search = ''; u.hash = ''; return u.href; } catch (_) { return 'HTTP endpoint'; } }
function flowOpenQuery(run, index = 0) {
  const part = run.queries[index];
  FLOW.query = { cy: part.cy, params: JSON.stringify(part.params || {}, null, 2), title: part.title, origin: run, index, result: null };
  go('lab');
}
function flowTable(columns, rows, label) {
  const wrap = uiEl('div', 'tbl'); wrap.tabIndex = 0; wrap.setAttribute('role', 'region'); wrap.setAttribute('aria-label', label);
  const table = uiRender({ type: 'Table', props: { columns, rows } }); table.classList.add('flow-table');
  columns.forEach((name, index) => { if (['Result', 'Rule', 'Score', 'Value', 'Points', 'Weight'].includes(name)) for (const row of table.rows) if (row.cells[index]) row.cells[index].classList.add('compact'); });
  wrap.appendChild(table); return wrap;
}
function flowNotice(root, text, tone = '') { root.appendChild(uiRender({ type: 'Callout', props: { text, tone } })); }
function flowRefs(root, ids) {
  const unique = [...new Set(ids)].filter(x => typeof x === 'string').slice(0, 24);
  if (!unique.length) return;
  const refs = Q('MATCH (n) WHERE n.id IN $ids RETURN n.id AS id, coalesce(n.text, n.name, n.id) AS label ORDER BY id LIMIT 12', { ids: unique });
  if (!refs.length) return;
  const list = uiEl('div', 'door-sources');
  for (const ref of refs) list.appendChild(uiRender({ type: 'NodeRef', props: { id: ref.id, label: ref.label } }, { act: (_, p) => go('graph', p.id) }));
  root.appendChild(list);
}
function queryContext(state) {
  const from = state.origin && state.origin.question;
  if (from && FLOW.question && from !== FLOW.question) return '<p class="question-context"><span>From an earlier question</span> ' + esc(from) + '</p>';
  return flowContext();
}
function renderQuery(root) {
  if (!FLOW.query) FLOW.query = { cy: DOM.lab.qs[0][2], params: '{}', title: 'Free query', result: null };
  const state = FLOW.query;
  root.innerHTML = '<div class="apphead"><h2>Work with the query</h2><p>Start from an answer or write a query. Changes run in this browser’s copy of the graph.</p></div>' + queryContext(state) +
    '<section class="panel query-workspace"><div class="workbench-title"><h3 id="query-title"></h3><div class="bar"><button class="chip" id="query-trace" type="button">Trace run</button><button class="run" id="query-run" type="button">Run query</button></div></div>' +
    (state.origin && state.origin.queries.length > 1 ? '<label class="field">Answer part<select id="query-part">' + state.origin.queries.map((x, i) => '<option value="' + i + '">' + esc(x.title) + '</option>').join('') + '</select></label>' : '') +
    '<label class="field" for="query-cy">Cypher</label><textarea id="query-cy" class="cy" spellcheck="false"></textarea>' +
    '<details id="query-parameters"><summary>Parameters</summary><label class="field" for="query-params">JSON object</label><textarea id="query-params" class="cy" spellcheck="false"></textarea></details>' +
    '<p class="stat" id="query-status" role="status"></p><div id="query-result"></div></section>';
  const cy = root.querySelector('#query-cy'), params = root.querySelector('#query-params'), status = root.querySelector('#query-status'), out = root.querySelector('#query-result');
  root.querySelector('#query-title').textContent = state.title;
  cy.value = state.cy; params.value = state.params;
  root.querySelector('#query-parameters').open = state.params.trim() !== '{}';
  const dirty = () => { state.cy = cy.value; state.params = params.value; state.result = null; out.replaceChildren(); trace.disabled = true; status.textContent = 'Query changed. Run it to see a new result and trace.'; };
  cy.oninput = dirty; params.oninput = dirty;
  const part = root.querySelector('#query-part');
  if (part) { part.value = String(state.index); part.onchange = () => flowOpenQuery(state.origin, +part.value); }
  const trace = root.querySelector('#query-trace'); trace.disabled = !state.result;
  trace.onclick = () => flowTrace(state.result.trace);
  const display = () => {
    if (!state.result) { status.textContent = 'Run the query to see its result and trace.'; return; }
    const r = state.result;
    out.replaceChildren();
    if (r.error) flowNotice(out, r.error, 'red'); else out.appendChild(flowTable(r.columns, r.rows.map(row => r.columns.map(k => typeof row[k] === 'object' ? JSON.stringify(row[k]) : row[k])), 'Query results'));
    status.textContent = r.error ? 'Check this: the query did not run.' : flowRows(r.rows.length) + ' · ' + r.ms.toFixed(1) + ' ms · in this browser';
    trace.disabled = false;
  };
  root.querySelector('#query-run').onclick = async () => {
    state.cy = cy.value; state.params = params.value; state.result = null; trace.disabled = true;
    let values;
    try { values = JSON.parse(params.value); if (!values || Array.isArray(values) || typeof values !== 'object') throw new Error('Use a JSON object for parameters.'); }
    catch (e) { out.replaceChildren(); flowNotice(out, e.message, 'red'); status.textContent = 'Check the parameters, then run again.'; return; }
    const run = flowRun(FLOW.question || state.title, 'query');
    const record = { title: state.title, cy: cy.value, params: values, rows: [], ms: 0 }; run.queries.push(record);
    try { const r = await execute('wasm', cy.value, values); Object.assign(record, r); state.result = { ...r, trace: run }; }
    catch (e) { record.error = e.message; state.result = { error: e.message, trace: run }; }
    FLOW.run = run; FLOW.full = null; display();
  };
  cy.addEventListener('keydown', e => { if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') { e.preventDefault(); root.querySelector('#query-run').click(); } });
  display();
}
function traceNative(root, trace, recorded) {
  const section = uiEl('section', 'trace-section');
  section.appendChild(uiEl('h3', null, recorded ? 'Recorded backend example' : 'Local backend check'));
  flowNotice(section, recorded ? 'Recorded example from the repository. It is a separate execution, not a check of the current browser answer.' : 'A separate backend execution of this question. Its plan and checks do not validate an edited browser query.');
  section.appendChild(uiRender({ type: 'Text', props: { text: trace.question } }));
  section.appendChild(uiRender({ type: 'Badge', props: { text: trace.verdict.replaceAll('_', ' '), tone: trace.verdict === 'answer' ? 'green' : 'amber' } }));
  section.appendChild(uiRender({ type: 'Text', props: { text: trace.say } }));
  const gates = flowTable(['Check', 'Result', 'Why'], Object.values(trace.gates).map(g => [g.say, g.passed ? 'Passed' : 'Did not pass', g.why]), 'Backend checks'); gates.id = 'tr-gates'; section.appendChild(gates);
  const route = document.createElement('details'); route.className = 'trace-step'; route.id = 'tr-route'; route.innerHTML = '<summary>Question scores</summary>';
  route.appendChild(uiRender({ type: 'Text', props: { text: trace.calibration.say + ' ' + trace.calibration.checked_on } }));
  route.appendChild(flowTable(['Kind of question', 'Score'], Object.entries(trace.probabilities).map(([k, v]) => [k.replaceAll('_', ' '), v]), 'Question scores'));
  section.appendChild(route);
  const steps = uiEl('div', 'trace-steps'); steps.id = 'tr-steps'; section.appendChild(steps);
  for (const step of trace.steps) {
    const detail = document.createElement('details'); detail.className = 'trace-step';
    const summary = document.createElement('summary'); summary.textContent = step.n + '. ' + step.title; detail.appendChild(summary);
    detail.appendChild(uiRender({ type: 'Text', props: { text: step.why } }));
    if (step.kind === 'badge' && step.data.rubric) { const rubric = flowTable(['Criterion', 'Value', 'Points', 'Weight'], step.data.rubric.map(x => [x.criterion, x.value, x.points, x.weight]), 'Trust badge rubric'); rubric.id = 'tr-rubric'; detail.appendChild(rubric); }
    const pre = uiEl('pre', 'cy', JSON.stringify(step.data, null, 2)); detail.appendChild(pre); steps.appendChild(detail);
  }
  root.appendChild(section);
}
function renderTrace(root) {
  const run = FLOW.run;
  root.innerHTML = '<div class="apphead"><h2>Answer trace</h2><p>The last execution, with its route, queries and evidence. Unsaved edits are not included.</p></div>';
  if (!run) {
    flowNotice(root, 'Ask a question or run a query to build a trace.');
    const ask = uiEl('button', 'chip', 'Ask a question'); ask.onclick = () => go('answer'); root.appendChild(ask);
    const sample = uiEl('button', 'chip', 'Open recorded example'); sample.id = 'trace-example';
    sample.onclick = () => { sample.disabled = true; traceNative(root, TRACE_EXAMPLE, true); }; root.appendChild(sample); root.insertAdjacentHTML('beforeend', discHtml(['law', 'finance', 'health'])); bindDisc(root); return;
  }
  root.insertAdjacentHTML('beforeend', '<section class="panel trace-summary"><div class="workbench-title"><h3>' + esc(run.kind === 'query' ? 'Query run' : 'Browser answer run') + '</h3><div class="bar"><button class="chip" id="trace-back">' + (run.kind === 'query' ? 'Back to query' : 'Back to question') + '</button><button class="chip" id="trace-download">Download trace</button></div></div><p class="trace-question"></p><div id="trace-kpis"></div></section><div id="trace-browser"></div><section class="panel trace-local"><h3>Full local checks</h3><p class="stat">The existing backend checks its own plan, evidence, Trust badge, receipt and alignment. These checks have not run for the browser answer.</p><div id="trace-local-actions"></div><p id="trace-status" class="stat" role="status"></p><div id="trace-native"></div></section>');
  root.querySelector('.trace-question').textContent = run.question;
  root.querySelector('#trace-back').onclick = () => go(run.returnTo || (run.kind === 'query' ? 'lab' : 'answer'));
  root.querySelector('#trace-download').onclick = () => {
    const blob = new Blob([JSON.stringify({ browser: run, backend: FLOW.full && FLOW.full.id === run.id ? FLOW.full.trace : null }, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob), a = document.createElement('a'); a.href = url; a.download = 'sovctx-trace.json'; a.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
  };
  const errors = run.queries.filter(q => q.error);
  root.querySelector('#trace-kpis').appendChild(uiRender({ type: 'Kpis', props: { items: [{ value: run.queries.length, label: 'queries run' }, { value: run.queries.reduce((n, q) => n + q.rows.length, 0), label: 'rows returned' }, { value: errors.length, label: 'query errors' }] } }));
  const browser = root.querySelector('#trace-browser');
  if (run.route) {
    browser.appendChild(uiEl('h3', null, 'Question route'));
    browser.appendChild(flowTable(['Kind', 'Rule', 'Words matched'], [[run.route.intent.replaceAll('_', ' '), run.route.rule ?? 'None', run.route.cues.join(', ') || 'None']], 'Browser question route'));
    if (run.route.ask) flowNotice(browser, run.route.ask);
  }
  if (!run.queries.length) flowNotice(browser, 'No query ran for this question. Read the route and answer for what is missing.');
  for (const [i, q] of run.queries.entries()) {
    const section = uiEl('section', 'panel trace-query'); section.appendChild(uiEl('h3', null, q.title));
    section.appendChild(uiEl('p', 'stat', q.error ? 'Did not run: ' + q.error : flowRows(q.rows.length) + ' · ' + q.ms.toFixed(1) + ' ms · ' + (q.transport === 'http' ? 'Relate HTTP · ' + q.endpoint : 'Relate WASM')));
    const edit = uiEl('button', 'chip', 'Open query'); edit.onclick = () => flowOpenQuery(run, i); section.appendChild(edit);
    const code = document.createElement('details'); code.className = 'trace-step'; code.innerHTML = '<summary>Query and parameters</summary>'; code.appendChild(uiEl('pre', 'cy', q.cy)); code.appendChild(uiEl('pre', 'cy', JSON.stringify(q.params, null, 2))); section.appendChild(code);
    if (!q.error && q.rows.length) { const columns = Object.keys(q.rows[0]); section.appendChild(flowTable(columns, q.rows.map(r => columns.map(k => typeof r[k] === 'object' ? JSON.stringify(r[k]) : r[k])), q.title + ' evidence')); }
    if (q.transport === 'http') flowNotice(section, 'This result came from a separate HTTP server. Its source identifiers are shown in the rows; the browser graph may differ.');
    else flowRefs(section, [...Object.values(q.params || {}), ...q.rows.flatMap(Object.values)]); browser.appendChild(section);
  }
  const actions = root.querySelector('#trace-local-actions'), native = root.querySelector('#trace-native'), status = root.querySelector('#trace-status');
  if (FLOW.full && FLOW.full.id === run.id) traceNative(native, FLOW.full.trace, false);
  if (location.protocol !== 'file:' && run.kind === 'question') {
    const check = uiEl('button', 'chip', 'Run local checks'); check.id = 'trace-check'; check.disabled = true; actions.appendChild(check);
    fetch('/api/ping').then(r => r.ok ? r.json() : null).then(ping => { if (ping && ping.get.includes('trace')) check.disabled = !!(FLOW.pending && FLOW.pending.id === run.id); else { check.remove(); flowNotice(actions, 'Full checks need the local sovctx server.'); } }).catch(() => { check.remove(); flowNotice(actions, 'The local backend is unavailable. The browser run remains available above.'); });
    if (FLOW.pending && FLOW.pending.id === run.id) status.textContent = 'Running the separate local backend checks…';
    check.onclick = async () => {
      const request = ++flowRequest; FLOW.pending = { id: run.id, request }; FLOW.full = null; native.replaceChildren();
      check.disabled = true; status.textContent = 'Running the separate local backend checks…';
      const controller = new AbortController(), timeout = setTimeout(() => controller.abort(), 120000);
      try {
        const response = await fetch('/api/trace?question=' + encodeURIComponent(run.question), { signal: controller.signal });
        const data = await response.json(); if (!response.ok) throw new Error(data.error || 'Local checks could not run.');
        if (data.source !== 'local-backend' || data.trace.schema !== 'sovctx-answer-trace/0.1' || data.trace.question !== run.question) throw new Error('The backend returned a different question or trace format.');
        if (FLOW.run !== run || !FLOW.pending || FLOW.pending.request !== request) return;
        FLOW.full = { id: run.id, trace: data.trace };
        if (cur === 'trace') { renderTrace($('app')); $('trace-status').textContent = 'Local backend checks completed. The browser run above is unchanged.'; }
      } catch (e) { if (FLOW.run === run && cur === 'trace') { renderTrace($('app')); $('trace-status').textContent = 'Check this: ' + e.message; } }
      finally { clearTimeout(timeout); if (FLOW.pending && FLOW.pending.request === request) { FLOW.pending = null; if (FLOW.run === run && cur === 'trace' && $('trace-check')) $('trace-check').disabled = false; } }
    };
  } else flowNotice(actions, run.kind === 'query' ? 'Native checks answer a plain question, not an edited query. The actual browser query and its result are shown above.' : 'Full checks need the local server. This browser trace does not mark them as passed.');
  root.insertAdjacentHTML('beforeend', discHtml(['law', 'finance', 'health'])); bindDisc(root);
}
