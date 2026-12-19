/* Builder view: pages, layouts, sources and bindings, drawn with the page's own components. Uses Builder, Landscape, Q, esc, $, uiRender, UI_SPEC from the page. */
/* Pin to Build: any view can hand Build a source and a widget. The document is read from and saved to the same browser key Build uses. */
function pinToBuild(src,widget){
 const B=Builder,LS=Landscape,KEY='sovctx-builder-v1';let doc;
 try{const t=localStorage.getItem(KEY);doc=t?B.importDoc(t,UI_SPEC,LS.validateSpec):B.newDoc()}catch(e){doc=B.newDoc()}
 let name=src.name,n=1;while(doc.sources.some(x=>x.name===name))name=src.name+(++n);
 const bad=B.checkSource({...src,name});if(bad.length)throw new Error(bad.join('; '));
 doc.sources.push({name,cypher:src.cypher,params:src.params||{}});
 const pg=doc.pages[0];let y=16;for(const i of pg.items)y=Math.max(y,i.y+i.h+16);
 const it=B.addItem(doc,pg.id,widget||'Table',{x:16,y});B.autoBind(it,name);if(src.title&&it.props.title!==undefined)it.props.title=src.title;
 try{localStorage.setItem(KEY,JSON.stringify(doc))}catch(e){}
 go('builder');return name}
function renderBuilder(root){
 const B=Builder,LS=Landscape,KEY='sovctx-builder-v1',CAT=UI_SPEC;
 const save=d=>{try{localStorage.setItem(KEY,JSON.stringify(d))}catch(e){}};
 let doc=null;try{const t=localStorage.getItem(KEY);if(t)doc=B.importDoc(t,CAT,LS.validateSpec)}catch(e){doc=null}
 let example=false;if(!doc){doc=B.starter();example=true}
 let hist=B.createHistory(()=>doc),pageId=doc.pages[0].id,sel=[],filt='all',hot=null,mode='edit',selSrc=null,guides=[],res={},ST=null,timer=0,disposed=false;
 root.innerHTML=`<div class="apphead"><h2>Build</h2><p>Lay out pages, attach data sources by dragging them onto widgets, and see every connection. Sources are read-only and bounded; rows are never saved in the document.</p></div>
 <div class="bld-bar ctl" role="toolbar" aria-label="Builder tools"><span id="bd-tabs" role="tablist" aria-label="Pages"></span>
  <span class="bd-group" role="group" aria-label="Pages"><button class="chip" id="bd-addp" type="button">New page</button><button class="chip" id="bd-gal-btn" type="button" aria-expanded="false">Add something</button></span>
  <span class="bd-group" role="group" aria-label="Edit"><button class="chip" id="bd-mode" type="button" aria-pressed="false">Preview</button><button class="chip" id="bd-undo" type="button">Undo</button><button class="chip" id="bd-redo" type="button">Redo</button></span>
  <span id="bd-align" class="bd-group" role="group" aria-label="Align"></span>
  <span class="bd-group" role="group" aria-label="File"><button class="chip" id="bd-export" type="button">Export</button><label class="chip" for="bd-file">Import</label><input id="bd-file" type="file" accept=".json,.sovws" hidden><button class="chip" id="bd-start" type="button">Starter</button></span></div>
 <div class="bd-gal" id="bd-gal" hidden></div>
 <div class="bd-sched ctl"><label for="bd-sched">Keep this up to date</label><select id="bd-sched"></select><button class="chip" id="bd-now" type="button">Refresh now</button><button class="chip" id="bd-take" type="button" aria-pressed="false">Take over</button><span class="stat" id="bd-last" role="status"></span></div>
 <div class="bd-run" id="bd-run" hidden aria-hidden="true"></div>
 <div class="bd-sum" id="bd-sum"></div>
 <p class="stat" id="bd-note" role="status" aria-live="polite"></p>
 <div class="bld" id="bd-main"><aside class="bld-rail" id="bd-rail" aria-label="Sources, state and widgets"></aside><div class="bld-stagewrap"><div class="bld-page" id="bd-page" tabindex="0" aria-label="Page canvas. Arrow keys move the selected widget, Delete removes it."></div></div><aside class="bld-insp" id="bd-insp" aria-label="Inspector"></aside><svg class="bld-links" id="bd-links" aria-hidden="true"></svg></div>`;
 const pageEl=$('bd-page'),note=$('bd-note');
 const say=m=>{note.textContent=m};
 const pg=()=>B.page(doc,pageId);const item=id=>pg().items.find(i=>i.id===id);
 const commit=(label)=>{save(doc);if(label)say(label)};
 const mutate=(fn,label)=>{hist.push();fn();example=false;commit(label);draw()};
 /* ---- state store and sources ---- */
 function mkState(){ST=LS.createState(doc.state);ST.subscribe(()=>{if(mode==='preview'||true){clearTimeout(timer);timer=setTimeout(()=>{if(pageEl.isConnected){runDependents();drawItems()}},90)}})}
 const stateVals=()=>ST.all();
 function runSource(s){const bad=B.checkSource(s);if(bad.length){res[s.name]={error:bad.join('; ')};return}
  try{const p=B.paramsFor(s,stateVals(),LS.bindValue);res[s.name]={rows:Q(s.cypher,p)}}catch(e){res[s.name]={error:String(e.message||e)}}}
 const runAll=()=>{res={};doc.sources.forEach(runSource)};
 const runDependents=()=>doc.sources.forEach(s=>{if(JSON.stringify(s.params||{}).includes('{{state.'))runSource(s)});
 const scope=()=>{const sc={state:stateVals()};for(const s of doc.sources){const r=res[s.name];if(r&&r.rows)sc[s.name]=B.shapes(r.rows)}return sc};
 /* ---- drawing ---- */
 function draw(){drawSummary();drawTabs();drawRail();drawItems();drawInspector();drawAlign();$('bd-undo').disabled=!hist.canUndo();$('bd-redo').disabled=!hist.canRedo();$('bd-mode').textContent=mode==='edit'?'Preview':'Edit';$('bd-mode').setAttribute('aria-pressed',mode==='preview');root.classList.toggle('bld-preview',mode==='preview');requestAnimationFrame(drawLinks)}
 const FILT=[['all','All'],['bound','Bound'],['unbound','Not bound'],['attention','Needs attention']];
 const keepIt=(st)=>filt==='all'||st===filt||(filt==='attention'&&(st==='failed'||st==='empty'));
 function drawSummary(){const el=$('bd-sum');if(mode==='preview'){el.hidden=true;return}el.hidden=false;const c=B.summary(doc,pageId,res);
  const n=k=>k==='all'?c.widgets:k==='bound'?c.bound:k==='unbound'?c.unbound:c.attention;
  el.innerHTML=`<span class="stat"><b>${c.widgets}</b> widgets · <b>${c.sources}</b> sources · <b>${c.links}</b> connections${c.attention?` · <b class="bad">${c.attention}</b> need attention`:''}</span><span class="bd-filter" role="radiogroup" aria-label="Show widgets">${FILT.map(([k,l])=>`<button type="button" role="radio" class="chip" aria-checked="${filt===k}" data-f="${k}" ${k!=='all'&&!n(k)?'disabled':''}>${l} <small>${n(k)}</small></button>`).join('')}</span>`;
  el.querySelectorAll('[data-f]').forEach(b=>{b.onclick=()=>{filt=b.dataset.f;draw()};b.onkeydown=e=>{const ks=FILT.map(x=>x[0]).filter(k=>k==='all'||n(k)),i=ks.indexOf(filt),d=e.key==='ArrowRight'?1:e.key==='ArrowLeft'?-1:0;if(d){e.preventDefault();filt=ks[(i+d+ks.length)%ks.length];draw();el.querySelector(`[data-f="${filt}"]`).focus()}}})}
 function light(ref){hot=ref;const rel=ref?B.related(doc,pageId,ref):null;
  pageEl.querySelectorAll('.bld-item').forEach(e=>e.classList.toggle('dim',!!rel&&!rel.widgets.has(e.dataset.id)));
  root.querySelectorAll('[data-src],[data-state]').forEach(e=>{const k=e.dataset.src?'src:'+e.dataset.src:'state:'+e.dataset.state;e.classList.toggle('dim',!!rel&&!rel.refs.has(k))})}
 function drawTabs(){const t=$('bd-tabs');t.textContent='';doc.pages.forEach(p=>{const b=document.createElement('button');b.type='button';b.className='chip';b.setAttribute('role','tab');b.setAttribute('aria-selected',p.id===pageId);b.textContent=p.name;
   b.onclick=()=>{pageId=p.id;sel=[];draw()};b.ondblclick=()=>{const n=prompt('Page name',p.name);if(n)mutate(()=>{p.name=n.slice(0,40)})};t.appendChild(b)})}
 $('bd-addp').onclick=()=>mutate(()=>{const p={id:'p'+Date.now().toString(36),name:'Page '+(doc.pages.length+1),items:[]};doc.pages.push(p);pageId=p.id;sel=[]},'Page added. Double-click a tab to rename it.');
 function drawRail(){const r=$('bd-rail');if(mode==='preview'){r.hidden=true;return}r.hidden=false;
  const srcs=doc.sources.map(s=>{const x=res[s.name];const st=!x?'':x.error?'error':x.rows.length?x.rows.length+' rows':'no rows';return `<div class="bd-chip${selSrc===s.name?' on':''}" draggable="true" data-src="${esc(s.name)}" tabindex="0" role="button" aria-label="Source ${esc(s.name)}, ${esc(st)}"><b>${esc(s.name)}</b><small class="${x&&x.error?'bad':''}">${esc(st)}</small></div>`}).join('')||'<p class="stat">No sources yet.</p>';
  const states=Object.keys(doc.state).map(k=>`<div class="bd-chip st" data-state="${esc(k)}"><b>state.${esc(k)}</b><small>${esc(String(ST.get(k)))}</small></div>`).join('');
  r.innerHTML=`<h3>Sources</h3><div id="bd-srcs">${srcs}</div><button class="chip" id="bd-addsrc" type="button">Add source</button><h3>State</h3><div>${states}</div><button class="chip" id="bd-addst" type="button">Add state</button>
   <h3>Widgets</h3><div class="bd-pal">${B.TYPES.map(t=>`<button class="chip" type="button" draggable="true" data-w="${t}">${t}</button>`).join('')}</div>${example?'<p class="stat">The starter page is an example over this graph.</p>':''}`;
  r.querySelectorAll('[data-src]').forEach(c=>{c.ondragstart=e=>e.dataTransfer.setData('text/x-src',c.dataset.src);c.onclick=()=>{selSrc=c.dataset.src;sel=[];draw()};c.onmouseenter=()=>light('src:'+c.dataset.src);c.onmouseleave=()=>light(null);c.onfocus=()=>light('src:'+c.dataset.src);c.onblur=()=>light(null);c.onkeydown=e=>{if(e.key==='Enter')c.click()}});
  r.querySelectorAll('[data-state]').forEach(c=>{c.onmouseenter=()=>light('state:'+c.dataset.state);c.onmouseleave=()=>light(null)});
  r.querySelectorAll('[data-w]').forEach(c=>{c.ondragstart=e=>e.dataTransfer.setData('text/x-widget',c.dataset.w);c.onclick=()=>addWidget(c.dataset.w)});
  $('bd-addsrc').onclick=()=>{selSrc='__new';sel=[];draw()};
  $('bd-addst').onclick=()=>{const k=prompt('State key (letters, digits, underscore)');if(k&&/^[A-Za-z_]\w*$/.test(k)&&k!=='state'&&!doc.state[k])mutate(()=>{doc.state[k]={type:'number',min:0,max:100,default:10,label:k};mkState()},'State key added.')}}
 function addWidget(t,at){let y=16;for(const i of pg().items)y=Math.max(y,i.y+i.h+16);let it;mutate(()=>{it=B.addItem(doc,pageId,t,at||{x:16,y})},t+' added.');sel=[it.id];draw()}
 function drawItems(){pageEl.textContent='';const sc=scope(),ctx={state:ST,act:(a,p)=>{}};
  const items=pg().items.slice();if(mode==='preview'&&innerWidth<700)items.sort((a,b)=>a.y-b.y||a.x-b.x);
  let H=480;for(const it of pg().items)H=Math.max(H,it.y+it.h+40);if(mode==='edit')pageEl.style.minHeight=H+'px';else pageEl.style.minHeight='';
  const stt=B.statusOf(doc,pageId,res);
  for(const it of items){const el=document.createElement('div');el.className='bld-item'+(sel.includes(it.id)?' sel':'')+(mode==='edit'&&!keepIt(stt[it.id])?' dim':'');el.dataset.id=it.id;el.style.cssText=`left:${it.x}px;top:${it.y}px;width:${it.w}px;height:${it.h}px`;
   const miss=[],props=LS.bindValue(it.props,sc,miss),waiting=Object.entries(it.props).some(([k,v])=>typeof v==='string'&&/\{\{!?(\w+)/.test(v)&&doc.sources.some(s=>v.includes('{{'+s.name+'.')&&!(res[s.name]&&res[s.name].rows)));
   const bad=doc.sources.find(s=>JSON.stringify(it.props).includes('{{'+s.name+'.')&&res[s.name]&&res[s.name].error);
   const inner=document.createElement('div');inner.className='bld-body';
   if(bad){inner.innerHTML=`<div class="cv-note red" role="alert">${esc(bad.name)} failed: ${esc(res[bad.name].error)} <button class="chip" type="button" data-retry="${esc(bad.name)}">Retry</button></div>`}
   else if(waiting){inner.innerHTML='<div class="cv-note">Waiting for data…</div>'}
   else{inner.appendChild(uiRender({type:it.type,props:props},ctx));const empty=Object.entries(it.props).some(([k,v])=>typeof v==='string'&&v.includes('.')&&Array.isArray(props[k])&&!props[k].length&&doc.sources.some(s=>v.includes('{{'+s.name+'.')));if(empty)inner.appendChild(Object.assign(document.createElement('div'),{className:'cv-note',textContent:'No rows.'}))}
   el.appendChild(inner);
   if(mode==='edit'){el.onmouseenter=()=>light(it.id);el.onmouseleave=()=>light(null);const h=document.createElement('div');h.className='bld-h';h.title='Resize';el.appendChild(h);wire(el,it,h)}
   if(mode==='preview'&&innerWidth<700){el.style.cssText='position:static;width:auto;height:auto;margin-bottom:8px'}
   pageEl.appendChild(el)}
  const g=document.createElementNS('http://www.w3.org/2000/svg','svg');g.setAttribute('class','bld-guides');g.id='bd-guides';pageEl.appendChild(g);drawGuides();
  pageEl.querySelectorAll('[data-retry]').forEach(b=>b.onclick=e=>{e.stopPropagation();const s=doc.sources.find(x=>x.name===b.dataset.retry);if(s){runSource(s);draw()}})}
 function drawGuides(){const g=$('bd-guides');if(!g)return;g.innerHTML=guides.map(q=>q.axis==='x'?`<line x1="${q.at}" x2="${q.at}" y1="${q.from}" y2="${q.to}"/>`:`<line y1="${q.at}" y2="${q.at}" x1="${q.from}" x2="${q.to}"/>`).join('')}
 /* ---- pointer: move, resize, select ---- */
 function wire(el,it,h){
  el.onpointerdown=e=>{if(e.target.closest('input,select,button,textarea'))return;pageEl.focus({preventScroll:true});
   if(e.shiftKey)sel=sel.includes(it.id)?sel.filter(x=>x!==it.id):[...sel,it.id];else if(!sel.includes(it.id))sel=[it.id];selSrc=null;
   const start={x:e.clientX,y:e.clientY},orig=pg().items.filter(i=>sel.includes(i.id)).map(i=>({i,x:i.x,y:i.y,w:i.w,h:i.h})),resizing=e.target===h;let moved=false;
   el.setPointerCapture(e.pointerId);
   const move=ev=>{const dx=ev.clientX-start.x,dy=ev.clientY-start.y;if(!moved&&Math.abs(dx)+Math.abs(dy)<4)return;if(!moved){hist.push();moved=true}
    const others=pg().items.filter(i=>!sel.includes(i.id));
    if(resizing){const o=orig.find(q=>q.i===it),s=B.snapSize({x:o.x,y:o.y,w:o.w+dx,h:o.h+dy},others);it.w=s.w;it.h=s.h;guides=s.guides}
    else if(orig.length===1){const o=orig[0],s=B.snapMove({x:o.x+dx,y:o.y+dy,w:o.w,h:o.h},others);it.x=s.x;it.y=s.y;guides=s.guides}
    else{orig.forEach(o=>{o.i.x=Math.max(0,B.snapN(o.x+dx));o.i.y=Math.max(0,B.snapN(o.y+dy))});guides=[]}
    el.style.left=it.x+'px';el.style.top=it.y+'px';el.style.width=it.w+'px';el.style.height=it.h+'px';orig.forEach(o=>{const q=pageEl.querySelector(`[data-id="${o.i.id}"]`);if(q){q.style.left=o.i.x+'px';q.style.top=o.i.y+'px'}});drawGuides();drawLinks()};
   const up=()=>{el.removeEventListener('pointermove',move);el.removeEventListener('pointerup',up);guides=[];if(moved){example=false;commit()}draw()};
   el.addEventListener('pointermove',move);el.addEventListener('pointerup',up)};
  el.ondragover=e=>{if(e.dataTransfer.types.includes('text/x-src')){e.preventDefault();el.classList.add('drop')}};el.ondragleave=()=>el.classList.remove('drop');
  el.ondrop=e=>{const n=e.dataTransfer.getData('text/x-src');el.classList.remove('drop');if(!n)return;e.preventDefault();e.stopPropagation();let ok=false;mutate(()=>{ok=B.autoBind(it,n)},ok?'':'');say(ok?`${n} attached to this ${it.type}.`:`A ${it.type} has nothing a source can fill.`);sel=[it.id];draw()}}
 pageEl.ondragover=e=>{if(e.dataTransfer.types.includes('text/x-widget'))e.preventDefault()};
 pageEl.ondrop=e=>{const t=e.dataTransfer.getData('text/x-widget');if(!t)return;e.preventDefault();const r=pageEl.getBoundingClientRect();addWidget(t,{x:Math.max(0,e.clientX-r.left),y:Math.max(0,e.clientY-r.top)})};
 pageEl.onpointerdown=e=>{if(e.target===pageEl&&mode==='edit'){sel=[];selSrc=null;draw()}};
 pageEl.onkeydown=e=>{if(mode!=='edit')return;const its=pg().items.filter(i=>sel.includes(i.id));
  if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='z'){e.preventDefault();e.shiftKey?redo():undo();return}
  if(!its.length)return;
  if(e.key==='Delete'||e.key==='Backspace'){e.preventDefault();mutate(()=>{pg().items=pg().items.filter(i=>!sel.includes(i.id));sel=[]},'Removed.')}
  else if(e.key.startsWith('Arrow')){e.preventDefault();const s=e.shiftKey?B.GRID:1;hist.push();its.forEach(i=>{if(e.key==='ArrowLeft')i.x=Math.max(0,i.x-s);if(e.key==='ArrowRight')i.x+=s;if(e.key==='ArrowUp')i.y=Math.max(0,i.y-s);if(e.key==='ArrowDown')i.y+=s});commit();draw()}};
 function undo(){const d=hist.undo();if(d){doc=d;fix();say('Undone.')}}function redo(){const d=hist.redo();if(d){doc=d;fix();say('Redone.')}}
 function fix(){if(!B.page(doc,pageId))pageId=doc.pages[0].id;sel=sel.filter(id=>pg().items.some(i=>i.id===id));save(doc);mkState();runAll();draw()}
  $('bd-undo').onclick=()=>{const d=hist.undo();if(d){doc=d;fix()}};$('bd-redo').onclick=()=>{const d=hist.redo();if(d){doc=d;fix()}};
 /* ---- align toolbar ---- */
 function drawAlign(){const a=$('bd-align');a.hidden=mode==='preview';if(mode==='preview')return;const n=sel.length;a.innerHTML=[['left','Align left'],['center','Align centres'],['right','Align right'],['top','Align top'],['middle','Align middles'],['bottom','Align bottom']].map(([m,l])=>`<button class="chip" type="button" data-a="${m}" ${n<2?'disabled':''} aria-label="${l}" title="${l}">${m[0].toUpperCase()+m.slice(1)}</button>`).join('')+['h','v'].map(m=>`<button class="chip" type="button" data-d="${m}" ${n<3?'disabled':''} aria-label="Distribute ${m==='h'?'horizontally':'vertically'}">${m==='h'?'Space across':'Space down'}</button>`).join('');
  a.querySelectorAll('[data-a]').forEach(b=>b.onclick=()=>mutate(()=>B.align(pg().items.filter(i=>sel.includes(i.id)),b.dataset.a)));a.querySelectorAll('[data-d]').forEach(b=>b.onclick=()=>mutate(()=>B.distribute(pg().items.filter(i=>sel.includes(i.id)),b.dataset.d)))}
 /* ---- inspector ---- */
 function drawInspector(){const el=$('bd-insp');if(mode==='preview'){el.hidden=true;return}el.hidden=false;
  if(selSrc){const s=selSrc==='__new'?{name:'',cypher:'MATCH (n) WHERE NOT n:Meta RETURN n.id AS id, coalesce(n.text, n.id) AS label ORDER BY label LIMIT $lim',params:{lim:'{{state.lim}}'}}:doc.sources.find(x=>x.name===selSrc);if(!s){selSrc=null;return drawInspector()}
   const r=res[s.name];el.innerHTML=`<h3>Source</h3><label>Name<input id="sf-name" value="${esc(s.name)}" aria-label="Source name"></label><label>Statement (read-only, needs LIMIT)<textarea id="sf-cy" rows="6" spellcheck="false">${esc(s.cypher)}</textarea></label><label>Parameters (JSON; {{state.key}} binds to state)<textarea id="sf-p" rows="2" spellcheck="false">${esc(JSON.stringify(s.params||{}))}</textarea></label>
    <div class="ctl"><button class="run" id="sf-save" type="button">${selSrc==='__new'?'Add':'Save and run'}</button>${selSrc==='__new'?'':'<button class="chip" id="sf-del" type="button">Remove</button>'}</div><p class="stat" id="sf-msg" role="status"></p>
    ${r&&r.rows?`<p class="stat">${r.rows.length} rows. Columns: ${esc(B.shapes(r.rows).cols.join(', '))}</p>`:''}${r&&r.error?`<div class="cv-note red">${esc(r.error)}</div>`:''}`;
   $('sf-save').onclick=()=>{let p;try{p=JSON.parse($('sf-p').value||'{}')}catch(e){$('sf-msg').textContent='Parameters are not valid JSON.';return}
    const n={name:$('sf-name').value.trim(),cypher:$('sf-cy').value,params:p},bad=B.checkSource(n);if(selSrc==='__new'&&doc.sources.some(x=>x.name===n.name))bad.push('name already used');if(selSrc!=='__new'&&n.name!==s.name&&doc.sources.some(x=>x.name===n.name))bad.push('name already used');
    if(bad.length){$('sf-msg').textContent=bad.join('; ');return}
    mutate(()=>{if(selSrc==='__new'){doc.sources.push(n)}else{const old=s.name;Object.assign(s,n);if(old!==n.name)doc.pages.forEach(pp=>pp.items.forEach(i=>{i.props=JSON.parse(JSON.stringify(i.props).split('{{'+old+'.').join('{{'+n.name+'.'))}))}runSource(doc.sources.find(x=>x.name===n.name))});selSrc=n.name;draw()};
   const dl=$('sf-del');if(dl)dl.onclick=()=>mutate(()=>{doc.sources=doc.sources.filter(x=>x!==s);delete res[s.name];selSrc=null},'Source removed. Widgets that used it show their empty state.');return}
  const its=pg().items.filter(i=>sel.includes(i.id));
  if(its.length!==1){el.innerHTML=`<h3>Inspector</h3><p class="stat">${its.length>1?its.length+' widgets selected. Use the align tools above.':'Select a widget to edit it, or a source to edit its statement. Drag a source chip onto a widget to attach it.'}</p>`;return}
  const it=its[0],sc=scope();
  const opts=p=>'<option value="">Typed value</option>'+doc.sources.map(s=>`<optgroup label="${esc(s.name)}">`+['cols','table','refs','series','kpis','list','count'].map(k=>`<option value="{{${s.name}.${k}}}"${it.props[p]===`{{${s.name}.${k}}}`?' selected':''}>${esc(s.name)} · ${k}</option>`).join('')+'</optgroup>').join('')+Object.keys(doc.state).map(k=>`<option value="{{state.${k}}}"${it.props[p]===`{{state.${k}}}`?' selected':''}>state · ${esc(k)}</option>`).join('');
  const props=Object.keys(CAT[it.type].props);
  el.innerHTML=`<h3>${esc(it.type)}</h3><div class="bd-xy">${['x','y','w','h'].map(k=>`<label>${k}<input type="number" step="8" data-g="${k}" value="${Math.round(it[k])}" aria-label="${k}"></label>`).join('')}</div>
   ${props.map(p=>{const v=it.props[p],bound=typeof v==='string'&&/\{\{/.test(v),lit=typeof v==='object'&&v!==null?JSON.stringify(v):String(v??'');const en=CAT[it.type].props[p].type==='enum';
    return `<div class="bd-prop"><label>${esc(p)}${CAT[it.type].props[p].required?' *':''}${en?`<select data-v="${p}">${CAT[it.type].props[p].values.map(x=>`<option${x===v?' selected':''}>${esc(x)}</option>`).join('')}</select>`:`<input data-v="${p}" value="${esc(lit)}" ${bound?'readonly':''} aria-label="${esc(p)}">`}</label>${en?'':`<select data-b="${p}" aria-label="Bind ${esc(p)} to">${opts(p)}</select>`}</div>`}).join('')}
   <div class="ctl"><button class="chip" id="bi-dup" type="button">Duplicate</button><button class="chip" id="bi-del" type="button">Remove</button></div>`;
  el.querySelectorAll('[data-g]').forEach(i=>i.onchange=()=>mutate(()=>{it[i.dataset.g]=Math.max(i.dataset.g==='w'||i.dataset.g==='h'?24:0,B.snapN(+i.value||0))}));
  el.querySelectorAll('[data-v]').forEach(i=>i.onchange=()=>mutate(()=>{const d=B.SIZES&&it.props[i.dataset.v];let v=i.value;if(typeof d==='object'&&d!==null){try{v=JSON.parse(v)}catch(e){v=d}}else if(typeof d==='number')v=+v;it.props[i.dataset.v]=v}));
  el.querySelectorAll('[data-b]').forEach(s=>s.onchange=()=>mutate(()=>{if(s.value)it.props[s.dataset.b]=s.value;else B.unbind(it,s.dataset.b)}));
  $('bi-del').onclick=()=>mutate(()=>{pg().items=pg().items.filter(i=>i!==it);sel=[]},'Removed.');
  $('bi-dup').onclick=()=>{let c;mutate(()=>{c=B.clone(it);c.id='w'+Date.now().toString(36);c.x+=16;c.y+=16;pg().items.push(c)});sel=[c.id];draw()}}
 /* ---- connection lines: source or state chip to every widget that reads it, drawn over the whole builder ---- */
 function drawLinks(){if(!pageEl.isConnected)return;const svg=$('bd-links'),main=$('bd-main');svg.innerHTML='';if(mode==='preview'||innerWidth<900)return;const mr=main.getBoundingClientRect();svg.setAttribute('viewBox',`0 0 ${mr.width} ${mr.height}`);svg.setAttribute('width',mr.width);svg.setAttribute('height',mr.height);
  const out=[];for(const l of B.links(doc,pageId)){const [kind,name]=l.from.split(':'),a=root.querySelector(kind==='src'?`[data-src="${CSS.escape(name)}"]`:`[data-state="${CSS.escape(name)}"]`),b=pageEl.querySelector(`[data-id="${l.to}"]`);if(!a||!b)continue;
   const ra=a.getBoundingClientRect(),rb=b.getBoundingClientRect(),pr=pageEl.getBoundingClientRect();if(rb.right<pr.left||rb.left>pr.right)continue;
   const x1=ra.right-mr.left,y1=ra.top+ra.height/2-mr.top,x2=Math.max(rb.left,pr.left)-mr.left,y2=Math.min(Math.max(rb.top+18,pr.top),pr.bottom)-mr.top,mx=(x1+x2)/2;
   const hot=sel.includes(l.to)||selSrc===name;out.push(`<path d="M${x1},${y1} C${mx},${y1} ${mx},${y2} ${x2},${y2}" class="${kind}${hot?' hot':''}"/><circle cx="${x2}" cy="${y2}" r="3" class="${kind}${hot?' hot':''}"/>`)}
  svg.innerHTML=out.join('')}
 /* ---- toolbar ---- */
 $('bd-mode').onclick=()=>{mode=mode==='edit'?'preview':'edit';sel=[];draw()};
 $('bd-export').onclick=()=>{const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([JSON.stringify(doc,null,1)],{type:'application/json'}));a.download='workspace.sovws';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000);say('Exported. The file holds layout, statements and bindings, not rows.')};
 $('bd-file').onchange=async e=>{const f=e.target.files[0];if(!f)return;try{const d=B.importDoc(await f.text(),CAT,LS.validateSpec);hist.push();doc=d;pageId=d.pages[0].id;sel=[];example=false;save(doc);mkState();runAll();draw();say('Imported '+f.name+'.')}catch(err){say('Could not import: '+err.message)}e.target.value=''};
 $('bd-start').onclick=()=>{hist.push();doc=B.starter();pageId=doc.pages[0].id;sel=[];example=true;save(doc);mkState();runAll();draw();say('Starter loaded: an example over this graph.')};
 const ro=new ResizeObserver(()=>{if(!pageEl.isConnected){ro.disconnect();return}drawLinks()});ro.observe($('bd-main'));
 pageEl.parentElement.addEventListener('scroll',drawLinks);
 /* ---- add something (ready-made cards) and refresh schedule; both plain choices, no query text shown ---- */
 const SKEY='sovctx-builder-sched-v1';let sch={id:'open',last:0};try{Object.assign(sch,JSON.parse(localStorage.getItem(SKEY)||'{}'))}catch(e){}
 const saveSch=()=>{try{localStorage.setItem(SKEY,JSON.stringify(sch))}catch(e){}};
 const fmtT=t=>t?new Date(t).toLocaleString([], {hour:'2-digit',minute:'2-digit',month:'short',day:'numeric'}):'not yet';
 const lastLine=()=>{const s=B.SCHEDULES.find(x=>x.id===sch.id);$('bd-last').textContent='Last refreshed '+fmtT(sch.last)+'. '+(s.ms?'Refreshes on its own while this page is open, and catches up when you come back.':'Refreshes each time you open this page.')};
 /* Watch it run: a refresh is shown as steps, one line, and you can take over (pause the schedule) and hand back. Own design. */
 let paused=false,running=false;
 const runLine=(n,t,label,state)=>{const el=$('bd-run');el.hidden=false;el.dataset.state=state;el.innerHTML=`<span class="bd-ring" aria-hidden="true">${n}/${t}</span><span class="bd-runl${state==='working'?' shim':''}">${esc(label)}</span>`};
 async function refreshNow(){if(!pageEl.isConnected||running)return;running=true;res={};const steps=doc.sources.map(s=>['Reading '+s.name,()=>runSource(s)]);steps.push(['Filling the page',()=>drawItems()]);
  for(let i=0;i<steps.length;i++){runLine(i,steps.length,steps[i][0],'working');await new Promise(r=>setTimeout(r,steps.length>8?30:140));if(!pageEl.isConnected){running=false;return}steps[i][1]()}
  sch.last=Date.now();saveSch();drawRail();drawSummary();lastLine();runLine(steps.length,steps.length,'All steps done','done');running=false}
 $('bd-take').onclick=()=>{paused=!paused;$('bd-take').textContent=paused?'Hand back':'Take over';$('bd-take').setAttribute('aria-pressed',String(paused));say(paused?'You are in control: automatic refresh is paused.':'Handed back: automatic refresh is on.');if(paused)runLine(0,0,'Paused: you are in control','paused')}
 $('bd-sched').innerHTML=B.SCHEDULES.map(s=>`<option value="${s.id}">${s.label}</option>`).join('');$('bd-sched').value=sch.id;
 $('bd-sched').onchange=e=>{sch.id=e.target.value;saveSch();lastLine();say('Saved: '+B.SCHEDULES.find(x=>x.id===sch.id).label.toLowerCase()+'.')};
 $('bd-now').onclick=async()=>{await refreshNow();say('Refreshed.')};
 const tick=setInterval(()=>{if(!pageEl.isConnected){clearInterval(tick);return}if(!paused&&B.isDue(sch.id,sch.last,Date.now()))refreshNow()},15000);
 function drawGallery(){const g=$('bd-gal');g.innerHTML='<h3>Add something to this page</h3><div class="bd-cards">'+B.RECIPES.map(r=>`<button class="bd-card" type="button" data-r="${r.id}"><b>${esc(r.title)}</b><span>${esc(r.about)}</span><em>Add</em></button>`).join('')+'</div>';
  g.querySelectorAll('[data-r]').forEach(b=>b.onclick=()=>{const r=B.RECIPES.find(x=>x.id===b.dataset.r);let name=r.source.name,n=1;while(doc.sources.some(x=>x.name===name))name=r.source.name+(++n);
   let it;mutate(()=>{doc.sources.push({name,cypher:r.source.cypher,params:{...r.source.params}});let y=16;for(const i of pg().items)y=Math.max(y,i.y+i.h+16);it=B.addItem(doc,pageId,r.widget,{x:16,y});B.autoBind(it,name)},'Added: '+r.title+'.');sel=[it.id];runSource(doc.sources.find(x=>x.name===name));draw();g.hidden=true;$('bd-gal-btn').setAttribute('aria-expanded','false')})}
 $('bd-gal-btn').onclick=()=>{const g=$('bd-gal');g.hidden=!g.hidden;$('bd-gal-btn').setAttribute('aria-expanded',String(!g.hidden));if(!g.hidden)drawGallery()};
 mkState();runAll();sch.last=Date.now();saveSch();lastLine();draw();
}
