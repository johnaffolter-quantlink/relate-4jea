/* Radar view: amendments by jurisdiction on one clock, with what needs review beside them. Uses Lanes, Q, esc, $, go from the page. */
let lanesEngine=null;
function renderLanes(root){
 const KIND=['Watching','Needs review','Settled','Failed'],CLS=['run','need','done','fail'];
 if(!lanesEngine)lanesEngine=Lanes.engine($('lanes-wasm').textContent.trim());
 const E=lanesEngine;let filt=0,span=3650,pointed=-1,bin=-1,board=null;
 root.innerHTML=`<div class="apphead"><h2>Radar</h2><p>Amendments by jurisdiction and code book on one clock. A recent amendment that outdated decisions needs review. Review state is not kept here, so it stays until you open it.</p></div>
 <div class="ctl"><span id="ln-filter" role="radiogroup" aria-label="Show lanes"></span><label>Reach <select id="ln-span" aria-label="How far back"><option value="1095">3 years</option><option value="3650" selected>10 years</option><option value="36500">All</option></select></label><button class="chip" id="ln-pin" type="button">Add to Build</button><span class="stat" id="ln-eng"></span></div>
 <p class="stat" id="ln-sum" role="status" aria-live="polite">Loading…</p><div class="panel"><svg id="ln-curve" height="64" width="100%" role="img" aria-label="Amendments per period, by status"></svg></div>
 <div class="ln-grid"><div class="panel" id="ln-lanes" aria-label="Lanes"></div><div class="panel" id="ln-inbox" aria-label="Needs review"></div></div>`;
 let rows;try{rows=Q("MATCH (e:Event) OPTIONAL MATCH (e)-[:OUTDATES]->(o:Opinion) RETURN e.id AS id, coalesce(e.start_d, e.at) AS w, count(o) AS n, coalesce(e.text, e.id) AS t LIMIT $lim",{lim:8000})}catch(err){$('ln-sum').textContent='Could not read the graph: '+(err.message||err);return}
 board=Lanes.buildBoard(rows,{recent:365,maxLanes:24});
 if(!board.lanes.length){$('ln-sum').textContent='No dated amendments in this graph.';return}
 const packed=Lanes.pack(board);let R=null;
 function compute(){const since=board.until-span;R=E.run(board.lanes.length,packed,since,board.until,filt,40);return since}
 const xOf=(d,since)=>Math.max(0,Math.min(100,(d-since)/(board.until-since)*100));
 function draw(){const since=compute(),nl=board.lanes.length;
  $('ln-eng').textContent='Engine: '+(E.name==='wasm'?'Rust, WebAssembly':'JavaScript');
  $('ln-filter').innerHTML=[0,1,2,3].map(f=>{const label=f===0?'All':f===1?'Watching':f===2?'Needs review':'Failed',n=R.counts[f];return `<button type="button" class="chip" role="radio" aria-checked="${filt===f}" data-f="${f}" ${f&&!n?'disabled':''}>${label} <small>${n}</small></button>`}).join('');
  $('ln-filter').querySelectorAll('[data-f]').forEach(b=>{b.onclick=()=>{filt=+b.dataset.f;draw()};b.onkeydown=e=>{const ks=[0,1,2,3].filter(f=>!f||R.counts[f]),d=e.key==='ArrowRight'?1:e.key==='ArrowLeft'?-1:0;if(d){e.preventDefault();filt=ks[(ks.indexOf(filt)+d+ks.length)%ks.length];draw();$('ln-filter').querySelector(`[data-f="${filt}"]`).focus()}}});
  const need=board.tasks.filter(t=>t.status===1&&t.d>=since&&R.keep[t.li]);
  $('ln-sum').textContent=`${R.counts[0]} lanes · ${R.counts[2]} need review · ${need.reduce((a,t)=>a+t.n,0)} decisions flagged by recent amendments`;
  /* curve: stacked by status, one bar per period; hovering a bar points at the lanes that have an amendment in it */
  const svg=$('ln-curve'),W=Math.max(300,Math.round(svg.getBoundingClientRect().width)||600),nb=40,bw=(W-8)/nb;svg.setAttribute('viewBox','0 0 '+W+' 64');
  let mx=1;for(let b=0;b<nb;b++)mx=Math.max(mx,R.bins[b*4]+R.bins[b*4+1]+R.bins[b*4+2]+R.bins[b*4+3]);
  const col=['var(--blue)','var(--red)','var(--mute)','var(--ink)'];let h='';
  for(let b=0;b<nb;b++){let y=60;for(const k of [2,0,1,3]){const v=R.bins[b*4+k];if(!v)continue;const ht=48*v/mx;y-=ht;h+=`<rect x="${(4+b*bw+1).toFixed(1)}" y="${y.toFixed(1)}" width="${Math.max(1,bw-2).toFixed(1)}" height="${ht.toFixed(1)}" fill="${col[k]}" opacity="${bin>=0&&bin!==b?.25:k===2?.45:.9}"/>`}h+=`<rect data-b="${b}" x="${(4+b*bw).toFixed(1)}" y="0" width="${bw.toFixed(1)}" height="64" fill="transparent"/>`}
  svg.innerHTML=h;svg.querySelectorAll('[data-b]').forEach(r=>{r.onpointerenter=()=>{bin=+r.dataset.b;lanesDim(since)};r.onpointerleave=()=>{bin=-1;lanesDim(since)}});
  /* lanes */
  const el=$('ln-lanes');el.innerHTML=board.lanes.map((l,i)=>{if(!R.keep[i])return '';const st=R.status[i],ts=board.tasks.filter(t=>t.li===i&&t.d>=since);
   return `<div class="ln-lane" data-l="${i}" tabindex="0" aria-label="${esc(l.name)}: ${KIND[st]}, ${ts.length} amendments"><div class="ln-name"><span class="ln-dot ${CLS[st]}"></span>${esc(l.name)}<small>${ts.length}</small></div><div class="ln-track">${ts.map(t=>`<button type="button" class="ln-tick ${CLS[t.status]}" style="left:${xOf(t.d,since).toFixed(2)}%" data-id="${esc(t.id)}" aria-label="${esc(String(t.text).slice(0,80))}, ${Lanes.dayOf?'':''}${t.n} decisions outdated"></button>`).join('')}</div></div>`}).join('')||'<p class="stat">No lanes match this filter.</p>';
  el.querySelectorAll('.ln-lane').forEach(r=>{const i=+r.dataset.l;r.onpointerenter=()=>{pointed=i;lanesDim(since)};r.onpointerleave=()=>{pointed=-1;lanesDim(since)};r.onfocus=()=>{pointed=i;lanesDim(since)};r.onblur=()=>{pointed=-1;lanesDim(since)}});
  el.querySelectorAll('.ln-tick').forEach(b=>b.onclick=()=>go('graph',b.dataset.id));
  /* inbox */
  const top=need.sort((a,b)=>b.n-a.n).slice(0,12);
  $('ln-inbox').innerHTML=`<h3>Needs review</h3>`+(top.length?top.map(t=>`<div class="ln-card" data-l="${t.li}" tabindex="0" role="button" data-id="${esc(t.id)}"><b>${esc(String(t.text).slice(0,70))}</b><small>${esc(board.lanes[t.li].name)} · ${t.n} ${t.n===1?'decision':'decisions'}</small></div>`).join(''):'<p class="stat">Nothing needs review in this reach.</p>');
  $('ln-inbox').querySelectorAll('.ln-card').forEach(c=>{const i=+c.dataset.l;c.onclick=()=>go('graph',c.dataset.id);c.onkeydown=e=>{if(e.key==='Enter')c.click()};c.onpointerenter=()=>{pointed=i;lanesDim(since)};c.onpointerleave=()=>{pointed=-1;lanesDim(since)}});
  lanesDim(since)}
 function lanesDim(since){const inBin=new Set();if(bin>=0){const w=(board.until-since)/40;board.tasks.forEach(t=>{if(t.d>=since&&Math.min(39,Math.floor((t.d-since)/w))===bin)inBin.add(t.li)})}
  root.querySelectorAll('.ln-lane,.ln-card').forEach(e=>{const i=+e.dataset.l,dim=(pointed>=0&&i!==pointed)||(bin>=0&&!inBin.has(i));e.classList.toggle('dim',dim)})}
 $('ln-pin').onclick=()=>pinToBuild({name:'amendments',cypher:'MATCH (e:Event) OPTIONAL MATCH (e)-[:OUTDATES]->(o:Opinion) RETURN e.id AS id, coalesce(e.text, e.id) AS amendment, count(o) AS decisions ORDER BY decisions DESC LIMIT $lim',params:{lim:10}},'Table');
 $('ln-span').onchange=e=>{span=+e.target.value;draw()};
 const curve=$('ln-curve'),ro=new ResizeObserver(()=>{if(!curve.isConnected){ro.disconnect();return}draw()});ro.observe(curve);
 draw();
}
