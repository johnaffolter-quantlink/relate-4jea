/* Builder core: pure functions for layout, alignment, sources, bindings and the document. No DOM. Tested by tools/builder_check.js. */
const Builder=(function(){
const GRID=8,VERSION='sovctx-builder/0.1';
const SIZES={Text:[240,48],Kpis:[360,72],Table:[360,224],Chart:[320,200],Callout:[280,64],RefList:[320,96],Legend:[280,40],Control:[240,32],Badge:[88,24]};
const DEFAULTS={Text:{text:'Title',size:'title'},Kpis:{items:[{label:'Label',value:'0'}]},Table:{columns:['A','B'],rows:[['1','2']]},Chart:{title:'Chart',data:[{label:'a',value:1},{label:'b',value:2}]},Callout:{text:'Note'},RefList:{items:[]},Legend:{items:[]},Control:{kind:'range',bind:'lim',label:'Limit',min:1,max:50,step:1},Badge:{text:'Badge'}};
const TYPES=Object.keys(SIZES);
const snapN=(v,g)=>Math.round(v/(g||GRID))*(g||GRID);
let uid=0;const newId=p=>p+Date.now().toString(36)+(++uid).toString(36);
function newDoc(){const id=newId('p');return {v:VERSION,pages:[{id,name:'Page 1',items:[]}],sources:[],state:{lim:{type:'number',min:1,max:50,default:10,label:'Limit'}}}}
const clone=o=>JSON.parse(JSON.stringify(o));
const page=(doc,id)=>doc.pages.find(p=>p.id===id);
function addItem(doc,pageId,type,at){if(!SIZES[type])throw new Error('Unknown widget '+type);const [w,h]=SIZES[type],pg=page(doc,pageId);
 const it={id:newId('w'),type,x:snapN(at&&at.x||16),y:snapN(at&&at.y||16),w,h,props:clone(DEFAULTS[type])};pg.items.push(it);return it}
const rectOf=i=>({l:i.x,r:i.x+i.w,t:i.y,b:i.y+i.h,cx:i.x+i.w/2,cy:i.y+i.h/2});
/* snap a moving rect to the grid and to other widgets' edges and centres; returns the position and the guides to draw */
function snapMove(rect,others,tol,page_){tol=tol||6;const m=rectOf(rect);let dx=0,dy=0,gx=null,gy=null,bx=tol+1,by=tol+1;
 for(const o of others){const r=rectOf(o);
  for(const [a,bs] of [[m.l,[r.l,r.r,r.cx]],[m.r,[r.l,r.r,r.cx]],[m.cx,[r.l,r.r,r.cx]]])for(const b of bs){const d=b-a;if(Math.abs(d)<bx&&Math.abs(d)<=tol){bx=Math.abs(d);dx=d;gx={axis:'x',at:b,from:Math.min(m.t,r.t),to:Math.max(m.b,r.b)}}}
  for(const [a,bs] of [[m.t,[r.t,r.b,r.cy]],[m.b,[r.t,r.b,r.cy]],[m.cy,[r.t,r.b,r.cy]]])for(const b of bs){const d=b-a;if(Math.abs(d)<by&&Math.abs(d)<=tol){by=Math.abs(d);dy=d;gy={axis:'y',at:b,from:Math.min(m.l,r.l),to:Math.max(m.r,r.r)}}}}
 let x=rect.x+dx,y=rect.y+dy;if(!gx)x=snapN(x);if(!gy)y=snapN(y);
 x=Math.max(0,x);y=Math.max(0,y);return {x,y,guides:[gx,gy].filter(Boolean)}}
function snapSize(rect,others,tol,min){tol=tol||6;min=min||GRID*3;let r=rect.x+rect.w,b=rect.y+rect.h,gx=null,gy=null,bx=tol+1,by=tol+1;const r0=r,b0=b;
 for(const o of others){const q=rectOf(o);for(const c of [q.r,q.l,q.cx]){const d=Math.abs(c-r0);if(d<=tol&&d<bx){bx=d;r=c;gx={axis:'x',at:c,from:Math.min(rect.y,q.t),to:Math.max(rect.y+rect.h,q.b)}}}
  for(const c of [q.b,q.t,q.cy]){const d=Math.abs(c-b0);if(d<=tol&&d<by){by=d;b=c;gy={axis:'y',at:c,from:Math.min(rect.x,q.l),to:Math.max(rect.x+rect.w,q.r)}}}}
 if(!gx)r=snapN(r);if(!gy)b=snapN(b);return {w:Math.max(min,r-rect.x),h:Math.max(min,b-rect.y),guides:[gx,gy].filter(Boolean)}}
function align(items,mode){if(items.length<2)return items;const R=items.map(rectOf),
 l=Math.min(...R.map(r=>r.l)),r=Math.max(...R.map(r=>r.r)),t=Math.min(...R.map(r=>r.t)),b=Math.max(...R.map(r=>r.b));
 items.forEach(i=>{if(mode==='left')i.x=l;else if(mode==='right')i.x=r-i.w;else if(mode==='center')i.x=snapN((l+r)/2-i.w/2);else if(mode==='top')i.y=t;else if(mode==='bottom')i.y=b-i.h;else if(mode==='middle')i.y=snapN((t+b)/2-i.h/2)});return items}
function distribute(items,axis){if(items.length<3)return items;const h=axis==='h',k=h?'x':'y',s=h?'w':'h',a=items.slice().sort((p,q)=>p[k]-q[k]);
 const first=a[0][k],last=a[a.length-1][k]+a[a.length-1][s],total=a.reduce((n,i)=>n+i[s],0),gap=(last-first-total)/(a.length-1);let at=first;
 a.forEach(i=>{i[k]=Math.round(at);at+=i[s]+gap});return items}
/* ---- sources: bounded, read-only, parameterised ---- */
const WRITE=/\b(CREATE|DELETE|DETACH|SET|MERGE|REMOVE|DROP|LOAD|CALL|FOREACH)\b/i;
function checkSource(src){const e=[];if(!/^[A-Za-z_]\w*$/.test(src.name||''))e.push('name must be letters, digits and underscores');
 if(!src.cypher||!/\bMATCH\b|\bUNWIND\b|\bRETURN\b/i.test(src.cypher))e.push('needs a read statement');
 if(WRITE.test(String(src.cypher).replace(/'[^']*'|"[^"]*"/g,'')))e.push('writes are not allowed');
 if(!/\bLIMIT\s+(\$\w+|\d+)/i.test(src.cypher||''))e.push('needs LIMIT');return e}
function paramsFor(src,stateVals,bindValue){const out={};for(const [k,v] of Object.entries(src.params||{}))out[k]=typeof v==='string'&&v.includes('{{')?bindValue(v,{state:stateVals}):v;return out}
/* result rows -> the shapes widgets bind to */
function shapes(rows){rows=Array.isArray(rows)?rows:[];const all=rows.length?Object.keys(rows[0]):[],hasId=rows.length>0&&rows.every(r=>r.id!=null),cols=hasId?all.filter(c=>c!=='id'):all;const isNum=c=>rows.length&&rows.every(r=>Number.isFinite(+r[c])&&r[c]!==''&&r[c]!==null);
 const num=cols.filter(isNum),lab=cols.find(c=>!num.includes(c))||cols[0],val=num.find(c=>c!==lab);
 const first=rows[0]||{};
 return {rows,cols,count:rows.length,first,
  table:rows.map(r=>cols.map(c=>r[c]==null?'':typeof r[c]==='object'?JSON.stringify(r[c]):r[c])),
  refs:rows.map(r=>r.id!=null?String(r.id):null).filter(x=>x!=null).length===rows.length?rows.map(r=>String(r.id)):[],
  series:val?rows.slice(0,24).map(r=>({label:String(r[lab]).slice(0,24),value:+r[val]})):[],
  kpis:cols.slice(0,4).map(c=>({label:c,value:first[c]==null?'':String(first[c])})),
  list:rows.slice(0,24).map(r=>({ref:r.id!=null?String(r.id):String(r[lab]),label:String(r[lab]).slice(0,40),meta:val?String(r[val]):''}))}}
/* drop a source on a widget: bind the properties it can fill */
function autoBind(item,name){const p=item.props,t=item.type,r=`{{${name}.`;
 if(t==='Table'){p.columns=`${r}cols}}`;p.rows=`${r}table}}`;p.refs=`${r}refs}}`}
 else if(t==='Chart'){p.data=`${r}series}}`}
 else if(t==='Kpis'){p.items=`${r}kpis}}`}
 else if(t==='RefList'){p.items=`${r}list}}`}
 else if(t==='Legend'){p.items=`${r}series}}`}
 else if(t==='Text'||t==='Callout'||t==='Badge'){p.text=`${r}count|plural:row}}`}
 else return false;return true}
/* every connection on a page: source or state key -> widget property */
function links(doc,pageId){const out=[],pg=page(doc,pageId);if(!pg)return out;const names=new Set(doc.sources.map(s=>s.name));
 for(const it of pg.items){for(const [prop,v] of Object.entries(it.props)){
   if(typeof v==='string'){for(const m of v.matchAll(/\{\{!?([A-Za-z_]\w*)(?:\.(\w+))?/g)){if(names.has(m[1]))out.push({from:'src:'+m[1],to:it.id,prop});else if(m[1]==='state'&&m[2])out.push({from:'state:'+m[2],to:it.id,prop})}}
   if(prop==='bind'&&it.type==='Control'&&doc.state[v])out.push({from:'state:'+v,to:it.id,prop,write:true})}}
 return out}
/* one status per widget, for the filter and the summary strip: unbound (typed values only), bound, failed (a source it reads errored), empty (a source it reads returned no rows) */
function statusOf(doc,pageId,res){const out={},pg=page(doc,pageId),ln=links(doc,pageId);if(!pg)return out;
 for(const it of pg.items){const mine=ln.filter(l=>l.to===it.id&&l.from.startsWith('src:')).map(l=>l.from.slice(4));
  const reads=ln.some(l=>l.to===it.id&&!l.write);
  const bad=mine.some(n=>res[n]&&res[n].error),none=mine.some(n=>res[n]&&res[n].rows&&!res[n].rows.length);
  out[it.id]=bad?'failed':none?'empty':reads?'bound':'unbound'}return out}
function summary(doc,pageId,res){const st=statusOf(doc,pageId,res),c={widgets:0,bound:0,unbound:0,failed:0,empty:0};for(const k in st){c.widgets++;c[st[k]]++}
 c.sources=doc.sources.length;c.links=links(doc,pageId).length;c.attention=c.failed+c.empty;return c}
/* what lights up with a hovered thing: a source or state key -> its widgets; a widget -> its sources and keys */
function related(doc,pageId,ref){const ln=links(doc,pageId),w=new Set(),r=new Set();
 if(/^(src|state):/.test(ref)){r.add(ref);ln.filter(l=>l.from===ref).forEach(l=>w.add(l.to))}else{w.add(ref);ln.filter(l=>l.to===ref).forEach(l=>r.add(l.from))}
 return {widgets:w,refs:r}}
function unbind(item,prop){const d=DEFAULTS[item.type]||{};item.props[prop]=clone(d[prop]!==undefined?d[prop]:'')}
/* ---- document ---- */
function checkDoc(doc,catalog,validate){const bad=[];
 if(!doc||doc.v!==VERSION)return ['not a '+VERSION+' document'];
 if(!Array.isArray(doc.pages)||!doc.pages.length)return ['no pages'];
 const ids=new Set();
 for(const pg of doc.pages)for(const it of pg.items||[]){if(ids.has(it.id))bad.push('duplicate id '+it.id);ids.add(it.id);
  if(!SIZES[it.type]){bad.push('unknown widget '+it.type);continue}
  if(![it.x,it.y,it.w,it.h].every(Number.isFinite))bad.push('bad geometry on '+it.id);
  if(catalog&&validate)bad.push(...validate({type:it.type,props:it.props},catalog).map(x=>it.id+' '+x))}
 for(const s of doc.sources||[])bad.push(...checkSource(s).map(x=>'source '+s.name+': '+x));
 return bad}
function importDoc(text,catalog,validate){let d;try{d=JSON.parse(text)}catch(e){throw new Error('Not valid JSON')}
 d.sources=d.sources||[];d.state=d.state||{};const bad=checkDoc(d,catalog,validate);if(bad.length)throw new Error(bad.slice(0,3).join('; '));return d}
function createHistory(docOrGet,limit){const past=[],future=[];limit=limit||100;const cur=()=>typeof docOrGet==='function'?docOrGet():docOrGet;
 return {push(){past.push(JSON.stringify(cur()));if(past.length>limit)past.shift();future.length=0},
  undo(){if(!past.length)return null;future.push(JSON.stringify(cur()));return JSON.parse(past.pop())},
  redo(){if(!future.length)return null;past.push(JSON.stringify(cur()));return JSON.parse(future.pop())},
  canUndo:()=>past.length>0,canRedo:()=>future.length>0}}
/* a starter over this graph, labelled as an example by the view */
function starter(){const d=newDoc(),pid=d.pages[0].id;
 d.sources.push({name:'changes',cypher:'MATCH (e:Event)-[:OUTDATES]->(o:Opinion) RETURN e.id AS id, coalesce(e.text, e.id) AS amendment, count(o) AS decisions ORDER BY decisions DESC LIMIT $lim',params:{lim:'{{state.lim}}'}});
 d.sources.push({name:'statutes',cypher:'MATCH (o:Opinion)-[:RESTS_ON]->(s:Statute) RETURN s.id AS id, coalesce(s.text, s.id) AS statute, count(o) AS decisions ORDER BY decisions DESC LIMIT $lim',params:{lim:'{{state.lim}}'}});
 const T=addItem(d,pid,'Text',{x:16,y:16});T.props={text:'What changed, and what rests on it',size:'title'};T.w=480;
 const C=addItem(d,pid,'Control',{x:16,y:72});C.props={kind:'range',bind:'lim',label:'Rows',min:1,max:25,step:1};
 const A=addItem(d,pid,'Table',{x:16,y:120});A.w=368;A.h=240;autoBind(A,'changes');
 const B=addItem(d,pid,'Chart',{x:400,y:120});B.w=392;B.h=240;autoBind(B,'statutes');B.props.title='Most relied-on statutes';
 const K=addItem(d,pid,'Text',{x:400,y:72});K.props={text:'{{statutes.count|plural:statute}} shown',size:'body'};K.w=320;
 d.pages.push({id:newId('p'),name:'Detail',items:[]});
 const R=addItem(d,d.pages[1].id,'RefList',{x:16,y:16});autoBind(R,'changes');
 return d}
/* Ready-made things to add, in plain words, and refresh schedules. Data, not code: a new card is a new row. */
const RECIPES=[
 {id:'changes',title:'Recent law changes',about:'The amendments that outdated the most court decisions.',widget:'Table',source:{name:'law_changes',cypher:'MATCH (e:Event) OPTIONAL MATCH (e)-[:OUTDATES]->(o:Opinion) RETURN e.id AS id, coalesce(e.text, e.id) AS change, count(o) AS decisions ORDER BY decisions DESC LIMIT $lim',params:{lim:10}}},
 {id:'cited',title:'Most relied-on statutes',about:'Statutes that the most decisions rest on.',widget:'Table',source:{name:'top_statutes',cypher:'MATCH (o:Opinion)-[:RESTS_ON]->(s:Statute) RETURN s.id AS id, coalesce(s.text, s.id) AS statute, count(o) AS decisions ORDER BY decisions DESC LIMIT $lim',params:{lim:10}}},
 {id:'affected',title:'Decisions that may be out of date',about:'Court decisions whose statute was later amended.',widget:'RefList',source:{name:'affected_decisions',cypher:'MATCH (e:Event)-[:OUTDATES]->(o:Opinion) RETURN DISTINCT o.id AS id, coalesce(o.text, o.id) AS decision LIMIT $lim',params:{lim:15}}}
];
const SCHEDULES=[{id:'open',label:'Only when I open it',ms:0},{id:'min',label:'Every minute',ms:60000},{id:'hour',label:'Every hour',ms:3600000},{id:'day',label:'Every day',ms:86400000},{id:'week',label:'Every week',ms:604800000}];
function isDue(id,last,now){const s=SCHEDULES.find(x=>x.id===id);if(!s||!s.ms)return false;return !(last>0)||now-last>=s.ms}
return {RECIPES,SCHEDULES,isDue,GRID,VERSION,TYPES,SIZES,snapN,newDoc,addItem,rectOf,snapMove,snapSize,align,distribute,checkSource,paramsFor,shapes,autoBind,links,unbind,checkDoc,importDoc,statusOf,summary,related,createHistory,starter,page,clone};
})();
if(typeof module!=='undefined')module.exports=Builder;
