/* Landscape view: every node and link on one canvas. Uses Landscape (landscape.js), Q, esc, $, go, PALETTE and table from the page. */
const SEL=Landscape.selectionStore();
let threePromise=null;
function loadThree(){return threePromise||(threePromise=import(URL.createObjectURL(new Blob([$('threejs').textContent],{type:'text/javascript'}))))}
const LUI=JSON.parse($('landscape-ui').textContent);
/* The templates, queries, state definitions, labels and refs live in a small graph of their own (a second Relate in this tab),
   so the page reads them back with Cypher and the graph can answer "what binds this state key" the same way it answers anything else. */
function uiGraph(LS){
 if(!RelateDbClass)return null;
 const g=new RelateDbClass(),X=(cy,p)=>{const r=JSON.parse(g.execute(cy,p==null?null:JSON.stringify(p)));if(r.error)throw new Error(r.error);return r.rows};
 for(const L of ['UiState','UiQuery','UiLabel','UiTemplate'])X(`CREATE INDEX FOR (n:${L}) ON (n.id)`);
 for(const [k,d] of Object.entries(LUI.state))X('CREATE (:UiState {id:$id, def:$v})',{id:'state:'+k,v:JSON.stringify(d)});
 for(const [k,q] of Object.entries(LUI.queries))X('CREATE (:UiQuery {id:$id, cypher:$c, params:$p})',{id:'query:'+k,c:q.cypher,p:JSON.stringify(q.params||{})});
 for(const [k,t] of Object.entries(LUI.labels))X('CREATE (:UiLabel {id:$id, text:$t})',{id:'label:'+k,t});
 const refs=new Set();
 for(const [k,t] of Object.entries(LUI.templates)){const j=JSON.stringify(t);X('CREATE (:UiTemplate {id:$id, spec:$s})',{id:'template:'+k,s:j});
  const roots=new Set([...j.matchAll(/\{\{!?([A-Za-z_]\w*)/g)].map(m=>m[1]).concat([...j.matchAll(/"\$(?:if|each)":"!?([A-Za-z_]\w*)/g)].map(m=>m[1])).concat([...j.matchAll(/"bind":"(\w+)"/g)].map(m=>m[1])));
  for(const r of roots){
   if(LUI.state[r])X('MATCH (a:UiTemplate {id:$a}) WITH a MATCH (b:UiState {id:$b}) CREATE (a)-[:BINDS_STATE]->(b)',{a:'template:'+k,b:'state:'+r});
   if(LUI.queries[r])X('MATCH (a:UiTemplate {id:$a}) WITH a MATCH (b:UiQuery {id:$b}) CREATE (a)-[:USES_QUERY]->(b)',{a:'template:'+k,b:'query:'+r})}
  LS.refsOf(t).forEach(id=>refs.add(id))}
 return {X,counts:()=>({nodes:X('MATCH (n) RETURN count(n) AS c')[0].c,edges:X('MATCH ()-[r]->() RETURN count(r) AS c')[0].c}),
  template:k=>JSON.parse(X('MATCH (t:UiTemplate {id:$id}) RETURN t.spec AS s',{id:'template:'+k})[0].s),
  label:k=>X('MATCH (l:UiLabel {id:$id}) RETURN l.text AS t',{id:'label:'+k})[0].t,
  query:k=>{const r=X('MATCH (q:UiQuery {id:$id}) RETURN q.cypher AS c, q.params AS p',{id:'query:'+k})[0];return {cypher:r.c,params:JSON.parse(r.p)}},
  state:()=>Object.fromEntries(X('MATCH (s:UiState) RETURN s.id AS id, s.def AS d').map(r=>[r.id.slice(6),JSON.parse(r.d)])),
  binders:k=>X('MATCH (t:UiTemplate)-[:BINDS_STATE]->(s:UiState {id:$id}) RETURN t.id AS t',{id:'state:'+k}).map(r=>r.t.slice(9))}}
const LS_DOMAINS=['law','finance','health','assurance','geo','other'];
function renderLandscape(root){
 const LS=Landscape,caps=LS.detectCaps({window,document,navigator}),LIM=20000;
 root.innerHTML=`<div class="apphead"><h2>Landscape</h2><p>Every node and link in this graph on one canvas. Drag to pan, scroll to zoom, click a dot to select it.</p></div>
 <div class="ctl" role="group" aria-label="Landscape controls"><label>Find <input type="search" id="ls-q" placeholder="statute, decision, retracted" aria-label="Find nodes" autocomplete="off"></label>
  <span id="ls-dom" role="group" aria-label="Domains"></span>
  <label>Renderer <select id="ls-be" aria-label="Renderer"><option value="auto">Auto</option><option value="webgl">WebGL (three.js)</option><option value="canvas2d">Canvas 2D</option></select></label>
  <button class="chip" id="ls-fit" type="button">Fit</button></div>
 <div class="panel" id="ls-ctls"></div>
 <div class="panel ls-time"><div class="ctl"><button class="chip" id="ls-play" type="button" aria-pressed="false">Play</button><button class="chip" id="ls-today" type="button">Latest</button><span class="stat" id="ls-asof" role="status" aria-live="polite"></span></div><svg id="ls-tl" height="72" width="100%" role="img" aria-label="Timeline of dated nodes by year, with decisions flagged as the line. Click to set the as-of date."></svg><p class="stat" id="ls-agree"></p></div>
 <p class="stat" id="ls-stat" role="status" aria-live="polite">Loading the graph…</p>
 <div class="grid2"><div class="panel ls-wrap"><div class="ls-stage" id="ls-stage" tabindex="0" role="application" aria-label="Graph landscape. Arrow keys pan, plus and minus zoom, zero fits, N and Shift N step through neighbours, Enter opens the selection, Escape clears."></div>
  <div class="ls-tip" id="ls-tip" hidden></div><div class="ls-busy" id="ls-busy">Loading…</div></div>
  <div class="panel" id="ls-detail"><p class="stat">Select a dot to read it here.</p></div></div>
 <div id="ls-legend" class="panel"></div>
 <details class="opt" open><summary>Example analyses</summary><div id="ls-ana"></div></details>
 <details class="opt"><summary>Bindings in the graph</summary><div id="ls-bind"></div></details>
 <details class="opt"><summary>Renderer and this device</summary><div id="ls-caps" class="ctl"></div></details>
 <details class="opt"><summary>Most connected nodes</summary><div id="ls-list"></div></details>`;
 const stage=$('ls-stage'),stat=$('ls-stat'),busy=$('ls-busy');
 const fail=(m)=>{busy.hidden=true;stat.textContent='';stage.innerHTML=`<div class="err" role="alert">${esc(m)} <button class="chip" id="ls-retry" type="button">Try again</button></div>`;const b=$('ls-retry');if(b)b.onclick=()=>renderLandscape(root)};
 /* ----- data: two bounded, parameterised reads, then everything is in memory ----- */
 let nodes,links,UG=null;
 try{
  UG=uiGraph(LS);const qn=UG?UG.query('nodes'):LUI.queries.nodes,ql=UG?UG.query('links'):LUI.queries.links;
  nodes=Q(qn.cypher,qn.params);links=Q(ql.cypher,ql.params);
 }catch(e){fail('Could not read the graph: '+(e.message||e));return}
 if(!nodes.length){fail('The graph has no nodes yet.');return}
 nodes.forEach(n=>{if(n.w==null)n.w=null});
 const M=LS.buildTime(LS.buildModel(nodes,links)),truncated=nodes.length>=LIM||links.length>=LIM;
 const colors=new Uint8Array(M.n);nodes.forEach((nd,i)=>{const k=LS_DOMAINS.indexOf(nd.d);colors[i]=k<0?5:k});
 const hasTime=Number.isFinite(M.range[0]);
 /* ----- theme: CSS variables resolved to real colours for canvas and WebGL ----- */
 const norm=(()=>{const x=document.createElement('canvas').getContext('2d');return c=>{x.fillStyle='#000000';x.fillStyle=c;return x.fillStyle}})();
 const cssv=(c)=>{const m=/^var\((--[\w-]+)\)$/.exec(c);return m?getComputedStyle(document.documentElement).getPropertyValue(m[1]).trim()||'#5d6b85':c};
 const mk=()=>{const c=n=>norm(cssv('var(--'+n+')'));return {ink:c('ink'),mute:c('mute'),line:c('line'),red:c('red'),blue:c('blue'),card:c('card'),font:getComputedStyle(document.body).fontFamily||'sans-serif',
  domains:LS_DOMAINS.map(d=>norm(cssv(PALETTE[d]||'#5d6b85')))}};
 let theme=mk();
 /* ----- layout: worker when there is one, chunks on the main thread when there is not ----- */
 const k0=18,ITERS=M.n>8000?150:260,pos={x:new Float32Array(M.n),y:new Float32Array(M.n),grid:null};
 const v=LS.view();let userMoved=false,state,sel=[],hover=-1,match=null,backend=null,raf=0,disposed=false,worker=null,laidOut=false;
 const doms=new Array(LS_DOMAINS.length).fill(true);
 const setPos=(x,y)=>{pos.x=x;pos.y=y;pos.grid=LS.buildGrid(x,y,M.n,40)};
 setPos(pos.x,pos.y);
 /* state: one store; the controls, the timeline, the canvas and the panels all read and write it */
 const sdefs=UG?UG.state():LUI.state,ST=LS.createState(sdefs,{asOf:hasTime?M.range[1]:undefined});
 if(!hasTime)ST.defs.asOf.default=Infinity;
 let search=null,imp=null,pal=null;const DAY=86400000;
 const fd=LS.flagDays(M);
 const D=()=>hasTime?ST.get('asOf'):Infinity;
 const fx=()=>({D:D()>=M.range[1]?Infinity:D(),hop:imp&&ST.get('impact')?imp.hop:null});
 const recentSet=()=>{if(!ST.get('recent')||!hasTime)return null;const d=D(),m=new Uint8Array(M.n);for(let i=0;i<M.n;i++){const w=M.wd[i];if(w<=d&&w>d-365)m[i]=1}return m};
 const effMatch=()=>{const r=recentSet();if(!r)return match;if(!match)return r;const m=new Uint8Array(M.n);for(let i=0;i<M.n;i++)m[i]=match[i]&r[i];return m};
 const refresh=()=>{state=LS.nodeStates(M,sel,hover,effMatch(),fx());invalidate()};
 let legend=[];
 function applyTime(){LS.applyTime(M,D(),ST.get('stale'));if(backend&&backend.edgesChanged)backend.edgesChanged()}
 function applyColors(){const base=mk().domains,c=LS.colorBy(M,ST.get('color'),base,D());colors.set(c.colors);legend=c.legend;pal=ST.get('color')==='domain'?null:c.palette;
  theme.domains=pal?pal.map(x=>norm(x)):base;if(backend&&backend.recolor)backend.recolor()}
 const kinds=nodes.reduce((a,n)=>(a[n.l]=1,a),{});
 /* ----- canvases: a context type cannot change, so each backend gets fresh elements ----- */
 let cv,ov,statsRing=[],lastStats=null;
 function mountCanvases(){stage.textContent='';cv=document.createElement('canvas');ov=document.createElement('canvas');for(const c of [cv,ov]){c.className='ls-c';c.setAttribute('aria-hidden','true');stage.append(cv===c?c:c)}ov.style.pointerEvents='none'}
 function size(){const r=stage.getBoundingClientRect();v.w=Math.max(1,r.width);v.h=Math.max(1,r.height);for(const c of [cv,ov]){c.style.width=v.w+'px';c.style.height=v.h+'px'}
  if(backend)backend.resize(v.w,v.h,caps.dpr);ov.width=Math.round(v.w*caps.dpr);ov.height=Math.round(v.h*caps.dpr)}
 async function mount(name,note){
  if(backend){backend.dispose();backend=null}mountCanvases();let used=name,why=note||'';
  try{
   if(name==='webgl'){const THREE=await loadThree();backend=LS.createWebGL(THREE,cv,M,pos,theme,colors);
    const mine=backend;cv.addEventListener('webglcontextlost',e=>{if(backend!==mine)return;e.preventDefault();mount('canvas2d','WebGL context lost, using Canvas 2D.')});}
   else backend=LS.createCanvas2D(cv,ov)
  }catch(e){why='WebGL unavailable ('+(e.message||e)+'), using Canvas 2D.';used='canvas2d';mountCanvases();backend=LS.createCanvas2D(cv,ov)}
  if(!stage.isConnected){if(!disposed)dispose();return}
  size();if(!userMoved&&laidOut)LS.fitView(v,pos.grid.bbox,28);
  caps.used=used;caps.note=why;showCaps();refresh();
 }
 function showCaps(){const yes=b=>b?'yes':'no';$('ls-caps').innerHTML=`<span class="stat">In use: <b>${esc(caps.used||'')}</b>${caps.note?' · '+esc(caps.note):''}</span>
  <span class="stat">Canvas 2D ${yes(caps.canvas2d)} · WebGL2 ${yes(caps.webgl2)} · WebGPU ${yes(caps.webgpu)} (detected, not used) · OffscreenCanvas ${yes(caps.offscreen)} (not used) · Workers ${yes(caps.workers)} · ${caps.cores} cores · pixel ratio ${caps.dpr}</span>`}
 /* ----- drawing: on demand, never while idle ----- */
 function invalidate(){if(!raf&&!disposed)raf=requestAnimationFrame(frame)}
 function frame(){raf=0;if(!stage.isConnected){dispose();return}if(!backend||!state)return;
  const s=backend.draw(v,M,pos,state,colors,theme);lastStats=s;statsRing.push(s.ms);if(statsRing.length>40)statsRing.shift();
  LS.drawOverlay(ov.getContext('2d'),v,M,pos,state,hover,theme,caps.dpr);status()}
 function status(){if(!laidOut)return;const r=statsRing.slice().sort((a,b)=>a-b),med=r.length?r[r.length>>1]:0;
  stat.textContent=`${drawStatus.text?drawStatus.text+' · ':''}${backend.name==='webgl'?'WebGL':'Canvas 2D'} · draw ${med.toFixed(1)} ms · ${lastStats.nodes.toLocaleString()} nodes · ${lastStats.edges.toLocaleString()} links${lastStats.culled?` (${lastStats.culled.toLocaleString()} off screen or hidden)`:''}${truncated?' · first '+LIM.toLocaleString()+' only':''}`}
 function dispose(){disposed=true;if(worker){worker.terminate();worker=null}if(backend){backend.dispose();backend=null}ro.disconnect();themeObs.disconnect();unsub();cancelAnimationFrame(raf)}
 const ro=new ResizeObserver(()=>{if(!stage.isConnected){if(!disposed)dispose();return}if(hasTime&&$('ls-tl'))drawTimeline();if(!backend)return;size();if(!userMoved&&laidOut)LS.fitView(v,pos.grid.bbox,28);invalidate()});ro.observe(stage);
 const themeObs=new MutationObserver(()=>{Object.assign(theme,mk());applyColors();invalidate()});themeObs.observe(document.documentElement,{attributes:true,attributeFilter:['data-theme','class']});
 /* ----- selection: the shared store drives this view and any other that subscribes ----- */
 const unsub=SEL.subscribe(why=>{if(why!=='select'||!stage.isConnected)return;sel=[...SEL.ids].map(id=>M.idx.get(id)).filter(i=>i!=null);recomputeImpact();refresh();detail()});
 const LABEL=k=>UG?UG.label(k):LUI.labels[k],TPL=k=>UG?UG.template(k):LUI.templates[k];
 const select=i=>{if(i<0)SEL.clear();else SEL.set([M.nodes[i].id])};
 function center(i){userMoved=true;v.tx=v.w/2-pos.x[i]*v.k;v.ty=v.h/2-pos.y[i]*v.k;invalidate()}
 function detail(){const el=$('ls-detail');if(!sel.length){el.innerHTML='<p class="stat">'+esc(LABEL('empty'))+'</p>';return}
  const i=sel[0],nd=M.nodes[i],nb=[...LS.neighbors(M,i)].sort((a,b)=>M.degree(b)-M.degree(a)).slice(0,12);let staleN=0;for(let e=0;e<M.m;e++)if(M.stale[e]&&(M.es[2*e]===i||M.es[2*e+1]===i))staleN++;
  const scope={title:String(nd.t),degree:M.degree(i),flaggedLinks:staleN,when:Number.isNaN(M.wd[i])?null:M.wd[i],impact:imp&&ST.get('impact')?{total:imp.total}:null,depth:ST.get('depth'),
   neighbours:nb.map(j=>({ref:M.nodes[j].id,label:String(M.nodes[j].t).slice(0,44),meta:M.nodes[j].l}))};
  el.innerHTML=`<div class="stat" style="margin-bottom:8px"><span class="tag">${esc(nd.l)}</span><span class="tag">${esc(nd.d)}</span></div><div id="ls-dt"></div><div class="ctl"><button class="run" id="ls-open" type="button">Open in Explorer</button><button class="chip" id="ls-clear" type="button">Clear</button></div>`;
  $('ls-dt').appendChild(uiRender(LS.expandSpec(TPL('detail'),scope),UICTX));
  $('ls-open').onclick=()=>go('graph',nd.id);$('ls-clear').onclick=()=>SEL.clear()}
 /* ----- pointer and keyboard ----- */
 const rect=()=>stage.getBoundingClientRect();let drag=null;const pts=new Map(),tip=$('ls-tip');
 const hit=(cx,cy)=>{const r=rect(),[wx,wy]=LS.toWorld(v,cx-r.left,cy-r.top);return pos.grid?LS.nearest(pos.grid,wx,wy,10/v.k):-1};
 stage.addEventListener('pointerdown',e=>{stage.focus({preventScroll:true});stage.setPointerCapture(e.pointerId);pts.set(e.pointerId,[e.clientX,e.clientY]);drag={x:e.clientX,y:e.clientY,moved:false,d:pts.size===2?Math.hypot(...[...pts.values()].reduce((a,p)=>[a[0]-p[0],a[1]-p[1]],[0,0])):0}});
 stage.addEventListener('pointermove',e=>{
  if(pts.has(e.pointerId)){const prev=pts.get(e.pointerId);pts.set(e.pointerId,[e.clientX,e.clientY]);
   if(pts.size===2){const [a,b]=[...pts.values()],d=Math.hypot(a[0]-b[0],a[1]-b[1]);if(drag&&drag.d){const r=rect();LS.zoomAt(v,(a[0]+b[0])/2-r.left,(a[1]+b[1])/2-r.top,d/drag.d);drag.d=d;userMoved=true;invalidate()}return}
   if(drag){const dx=e.clientX-prev[0],dy=e.clientY-prev[1];if(Math.abs(e.clientX-drag.x)+Math.abs(e.clientY-drag.y)>4)drag.moved=true;if(drag.moved){v.tx+=dx;v.ty+=dy;userMoved=true;tip.hidden=true;invalidate()}return}}
  const i=hit(e.clientX,e.clientY);if(i!==hover){hover=i;SEL.setHover(i>=0?M.nodes[i].id:null);refresh();stage.style.cursor=i>=0?'pointer':'grab'}
  if(i>=0){const r=rect();tip.textContent=String(M.nodes[i].t).slice(0,80);tip.style.left=Math.min(e.clientX-r.left+12,r.width-180)+'px';tip.style.top=(e.clientY-r.top+12)+'px';tip.hidden=false}else tip.hidden=true});
 const up=e=>{pts.delete(e.pointerId);if(e.type==='pointerup'&&drag&&!drag.moved&&pts.size===0){const i=hit(e.clientX,e.clientY);select(i)}if(!pts.size)drag=null};
 stage.addEventListener('pointerup',up);stage.addEventListener('pointercancel',up);
 stage.addEventListener('pointerleave',()=>{if(hover>=0){hover=-1;SEL.setHover(null);refresh()}tip.hidden=true});
 stage.addEventListener('wheel',e=>{e.preventDefault();const r=rect();LS.zoomAt(v,e.clientX-r.left,e.clientY-r.top,Math.exp(-e.deltaY*(e.ctrlKey?0.01:0.0016)));userMoved=true;invalidate()},{passive:false});
 stage.addEventListener('dblclick',()=>{userMoved=false;LS.fitView(v,pos.grid.bbox,28);invalidate()});
 stage.addEventListener('keydown',e=>{const step=60;let h=true;
  if(e.key==='ArrowLeft')v.tx+=step;else if(e.key==='ArrowRight')v.tx-=step;else if(e.key==='ArrowUp')v.ty+=step;else if(e.key==='ArrowDown')v.ty-=step;
  else if(e.key==='+'||e.key==='=')LS.zoomAt(v,v.w/2,v.h/2,1.25);else if(e.key==='-')LS.zoomAt(v,v.w/2,v.h/2,0.8);
  else if(e.key==='0'){userMoved=false;LS.fitView(v,pos.grid.bbox,28)}
  else if(e.key==='Escape')SEL.clear();
  else if(e.key==='Enter'&&sel.length)go('graph',M.nodes[sel[0]].id);
  else if((e.key==='n'||e.key==='N')&&sel.length){const nb=[...LS.neighbors(M,sel[0])].sort((a,b)=>a-b);if(nb.length){const at=nb.indexOf(sel[1]!==undefined?sel[1]:-1);select(nb[(at+(e.shiftKey?nb.length-1:1))%nb.length]);}}
  else h=false;
  if(h){e.preventDefault();if(!e.key.startsWith('Esc')&&e.key!=='Enter'&&e.key.toLowerCase()!=='n')userMoved=true;invalidate()}});
 /* ----- search and domain filter work on arrays already in memory ----- */
 const lower=nodes.map(n=>String(n.t).toLowerCase()+' '+String(n.id).toLowerCase());
 function filter(){const q=$('ls-q').value.trim().toLowerCase(),anyOff=doms.some(x=>!x);
  if(!q&&!anyOff){match=null;refresh();return 0}
  match=new Uint8Array(M.n);let c=0,first=-1;for(let i=0;i<M.n;i++){if(doms[colors[i]]&&(!q||lower[i].includes(q))){match[i]=1;c++;if(first<0)first=i}}refresh();return first}
 $('ls-q').oninput=()=>{filter()};
 $('ls-q').onkeydown=e=>{if(e.key==='Enter'){const f=filter();if(f>=0){select(f);center(f)}}};
 const counts=new Array(LS_DOMAINS.length).fill(0);colors.forEach(c=>counts[c]++);
 $('ls-dom').innerHTML=LS_DOMAINS.map((d,k)=>counts[k]?`<button class="chip" type="button" data-k="${k}" aria-pressed="true" style="--c:${theme.domains[k]}">${esc(d)} ${counts[k].toLocaleString()}</button>`:'').join('');
 $('ls-dom').querySelectorAll('[data-k]').forEach(b=>b.onclick=()=>{const k=+b.dataset.k;doms[k]=!doms[k];b.setAttribute('aria-pressed',doms[k]);filter()});
 $('ls-fit').onclick=()=>{userMoved=false;LS.fitView(v,pos.grid.bbox,28);invalidate()};
 $('ls-be').onchange=e=>mount(LS.chooseBackend(caps,M.n,e.target.value));
 $('ls-list').innerHTML=table(['Node','Kind','Domain','Links'],[...Array(M.n).keys()].sort((a,b)=>M.degree(b)-M.degree(a)).slice(0,25).map(i=>({Node:String(M.nodes[i].t).slice(0,70),Kind:M.nodes[i].l,Domain:M.nodes[i].d,Links:M.degree(i)})));
 /* ----- templates drawn by the page's own generative-UI renderer ----- */
 const UICTX={state:ST,act:(a,p)=>{if(a==='focus'){const i=M.idx.get(p.id);if(i!=null){select(i);center(i)}}}};
 const recomputeImpact=()=>{imp=sel.length&&ST.get('impact')?LS.impact(M,sel[0],ST.get('depth'),5000):null};
 const fmtDay=d=>LS.isoOf(d);
 function drawControls(){const spec=LS.expandSpec(TPL('controls'),{min:hasTime?M.range[0]:0,max:hasTime?M.range[1]:0});const c=$('ls-ctls');c.textContent='';
  const ctl=spec.children.filter(n=>!(n.props.bind==='asOf'&&!hasTime));ctl.forEach(n=>c.appendChild(uiRender(n,UICTX)));
  const d=document.createElement('label');d.className='cv-ctl';const sp=document.createElement('span');sp.textContent='Hops';const sel2=document.createElement('input');sel2.type='range';sel2.min=1;sel2.max=4;sel2.value=ST.get('depth');sel2.setAttribute('aria-label','Impact hops');sel2.dataset.bind='depth';sel2.oninput=()=>ST.set('depth',+sel2.value);d.append(sp,sel2);c.appendChild(d)}
 function syncControls(){document.querySelectorAll('#ls-ctls [data-bind]').forEach(el=>{const v=ST.get(el.dataset.bind);if(el.type==='checkbox'){if(el.checked!==!!v)el.checked=!!v}else if(String(el.value)!==String(v))el.value=v})}
 function drawLegend(){const c=$('ls-legend');c.textContent='';c.appendChild(uiRender(LS.expandSpec(TPL('legend'),{legend}),UICTX))}
 /* timeline: dated nodes per year, decisions flagged by year-end, and the as-of marker */
 const bins=hasTime?LS.yearBins(M,()=>'all'):null;
 function drawTimeline(){const svg=$('ls-tl');if(!hasTime){svg.style.display='none';return}const W=Math.max(300,Math.round(svg.getBoundingClientRect().width)||600),P=22,n=bins.years.length;svg.setAttribute('viewBox','0 0 '+W+' 72');svg._W=W;const bw=(W-2*P)/n,all=bins.groups.all||[],mx=Math.max(1,...all),fm=Math.max(1,...bins.flagged);
  const x=d=>P+(d-M.range[0])/Math.max(1,M.range[1]-M.range[0])*(W-2*P);let h='';
  h+=all.map((c,i)=>`<rect x="${(P+i*bw+1).toFixed(1)}" y="${(50-44*c/mx).toFixed(1)}" width="${Math.max(1,bw-2).toFixed(1)}" height="${(44*c/mx).toFixed(1)}" fill="currentColor" opacity=".28"/>`).join('');
  h+=`<polyline fill="none" stroke="var(--red)" stroke-width="1.6" points="${bins.flagged.map((c,i)=>`${(P+i*bw+bw/2).toFixed(1)},${(50-44*c/fm).toFixed(1)}`).join(' ')}"/>`;
  const step=Math.max(1,Math.ceil(n/8));h+=bins.years.map((y,i)=>i%step?'':`<text x="${(P+i*bw).toFixed(1)}" y="64" style="font-size:var(--t-sm)" fill="currentColor" opacity=".7">${y}</text>`).join('');
  h+=`<line id="ls-mark" x1="${x(D()).toFixed(1)}" x2="${x(D()).toFixed(1)}" y1="2" y2="52" stroke="var(--blue)" stroke-width="2"/>`;svg.innerHTML=h;svg._x=x}
 const tlSet=e=>{const svg=$('ls-tl'),r=svg.getBoundingClientRect(),W=svg._W||600,px=(e.clientX-r.left)/r.width*W,t=(px-22)/(W-44);ST.set('asOf',Math.round(M.range[0]+Math.min(1,Math.max(0,t))*(M.range[1]-M.range[0])))};
 let tlDrag=false;$('ls-tl').onpointerdown=e=>{tlDrag=true;$('ls-tl').setPointerCapture(e.pointerId);tlSet(e)};$('ls-tl').onpointermove=e=>{if(tlDrag)tlSet(e)};$('ls-tl').onpointerup=()=>{tlDrag=false};
 let playT=0;const stopPlay=()=>{clearInterval(playT);playT=0;$('ls-play').setAttribute('aria-pressed','false');$('ls-play').textContent='Play'};
 $('ls-play').onclick=()=>{if(playT){stopPlay();return}const total=M.range[1]-M.range[0],step=Math.max(1,Math.round(total/120));if(D()>=M.range[1])ST.set('asOf',M.range[0]);$('ls-play').setAttribute('aria-pressed','true');$('ls-play').textContent='Pause';
  playT=setInterval(()=>{if(!stage.isConnected){clearInterval(playT);playT=0;return}const nx=Math.min(M.range[1],D()+step);ST.set('asOf',nx);if(nx>=M.range[1])stopPlay()},80)};
 $('ls-today').onclick=()=>{stopPlay();ST.set('asOf',M.range[1])};
 if(!hasTime){$('ls-play').hidden=true;$('ls-today').hidden=true}
 function drawStatus(){let shown=0,fl=0;const d=D();for(let i=0;i<M.n;i++){if(!(M.wd[i]>d))shown++;if(fd[i]<=d)fl++}
  const ag=LS.agreement(M,Infinity),b=(k,sc)=>LS.bindString(LABEL(k),sc);
  if(hasTime){$('ls-asof').textContent='As of '+fmtDay(d);$('ls-agree').textContent=b('agreement',ag)}else{$('ls-asof').textContent='';$('ls-agree').textContent='No dated nodes in this graph, so the timeline is off.'}
  drawStatus.text=b('status',{shown,total:M.n,asOf:d,flagged:fl})}
 /* example analyses: bounded queries from the graph's own templates, in-memory work for the rest */
 function pin(k,w,title){const q=UG?UG.query(k):LUI.queries[k];pinToBuild({name:k,cypher:q.cypher,params:q.params,title},w)}
 function drawAnalyses(){const c=$('ls-ana');
  const run=k=>{try{const q=UG?UG.query(k):LUI.queries[k];return Q(q.cypher,q.params)}catch(e){return []}};
  const rc=run('rootCauses'),st=run('statutes'),n=bins?bins.years.length:0,sk=Math.max(1,Math.ceil(n/10));
  const flagSeries=bins?bins.years.map((y,i)=>({label:String(y),value:bins.flagged[i]})).filter((_,i)=>i%sk===0||i===n-1):[];
  const dom=new Array(M.n);for(let i=0;i<M.n;i++){let m=0;const seen=new Set([M.nodes[i].d]);for(const j of LS.neighbors(M,i))seen.add(M.nodes[j].d);dom[i]=seen.size}
  const br=[...Array(M.n).keys()].filter(i=>dom[i]>=3).sort((a,b)=>dom[b]-dom[a]||M.degree(b)-M.degree(a)).slice(0,8).map(i=>({ref:M.nodes[i].id,label:String(M.nodes[i].t).slice(0,40),meta:dom[i]+' domains'}));
  const ag=LS.agreement(M,Infinity),scope={rootCauses:rc,rootRows:rc.map(r=>[String(r.text).slice(0,60),r.n]),rootRefs:rc.map(r=>r.id),statutes:st,statuteRows:st.map(r=>[String(r.text).slice(0,60),r.n]),statuteRefs:st.map(r=>r.id),
   flagSeries:flagSeries.length?flagSeries:[{label:'none',value:0}],bridges:br,agreementText:LS.bindString(LABEL('agreement'),ag)};
  c.textContent='';c.appendChild(uiRender(LS.expandSpec(TPL('analyses'),scope),UICTX));
  const bar=document.createElement('div');bar.className='ctl';for(const [k,w,l] of [['rootCauses','Table','Add amendments to Build'],['statutes','Chart','Add statutes chart to Build']]){const b=document.createElement('button');b.type='button';b.className='chip';b.textContent=l;b.onclick=()=>pin(k,w,l);bar.appendChild(b)}c.appendChild(bar)}
 function drawBindings(){const el=$('ls-bind');if(!UG){el.innerHTML='<p class="stat">The in-tab bindings graph is not available here, so the page reads its templates straight from the file.</p>';return}
  const k=UG.counts(),rows=Object.keys(ST.defs).map(key=>({State:key,Value:String(ST.get(key)),'Bound by':UG.binders(key).join(', ')||'none'}));
  el.innerHTML=`<p class="stat">${k.nodes} nodes and ${k.edges} links hold this view's templates, queries, state and labels. They are separate from the data graph above.</p>`+table(['State','Value','Bound by'],rows)}
 ST.subscribe(key=>{if(!stage.isConnected)return;
  if(key==='asOf'||key==='stale'){applyTime();if(key==='asOf')drawTimeline();applyColors()}
  if(key==='color')applyColors();
  if(key==='impact'||key==='depth'){recomputeImpact();detail()}
  syncControls();drawLegend();drawStatus();refresh();if(key==='asOf'&&hasTime&&$('ls-asof'))$('ls-asof').textContent='As of '+fmtDay(D())});
 drawControls();applyTime();applyColors();drawLegend();drawTimeline();drawStatus();drawAnalyses();drawBindings();
 /* ----- go ----- */
 mount(LS.chooseBackend(caps,M.n,'auto')).then(()=>{if(disposed)return;
  const total=ITERS,start=performance.now();
  const onFrame=(x,y,iter,done)=>{setPos(x,y);laidOut=true;if(backend&&backend.sync)backend.sync();if(!userMoved)LS.fitView(v,pos.grid.bbox,28);busy.hidden=iter>=total*0.15||done;if(!done)stat.textContent=`Laying out ${M.n.toLocaleString()} nodes… ${Math.round(100*iter/total)}%`;
   if(done){busy.hidden=true;lastLayoutMs=performance.now()-start;statsRing.length=0;if(!state)state=LS.nodeStates(M,sel,hover,match)}if(!state)state=LS.nodeStates(M,sel,hover,match);invalidate()};
  let lastLayoutMs=0;
  if(caps.workers){try{worker=new Worker(URL.createObjectURL(new Blob([LS.workerSource()],{type:'text/javascript'})));worker.onmessage=e=>onFrame(e.data.x,e.data.y,e.data.iter,e.data.done);worker.onerror=()=>{worker=null;inline()};worker.postMessage({n:M.n,es:M.es,seed:7,k:k0,iters:total,chunk:total>=200?20:10},[]);return}catch(e){worker=null}}
  inline();
  function inline(){const s=LS.layoutInit(M.n,M.es,7,k0);const tick=()=>{if(disposed)return;LS.layoutStep(s,10,total);onFrame(s.x.slice(),s.y.slice(),s.it,s.it>=total);if(s.it<total)setTimeout(tick,0)};tick()}
 });
}
