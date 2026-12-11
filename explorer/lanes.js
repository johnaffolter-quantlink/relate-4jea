/* Lanes engine: lane status, filter, counts and activity bins for a review board on one clock.
   Two implementations with one contract: a Rust module compiled to WebAssembly (crates/lanes-core) and a plain JS twin.
   tools/lanes_check.js runs both on the same inputs and requires identical results. */
const Lanes=(function(){
const RUNNING=0,WAITING=1,DONE=2,FAILED=3;
const rank=s=>s===FAILED?3:s===WAITING?2:s===RUNNING?1:0;
const matches=(s,f)=>f===0?true:f===1?s===RUNNING:f===2?(s===WAITING||s===FAILED):f===3?s===FAILED:false;
/* tasks: Float64Array of lane, start, end, status, weight per task */
function jsRun(nl,tasks,since,until,filter,nb){
 const status=new Float64Array(nl).fill(DONE),keep=new Float64Array(nl),counts=new Float64Array(4),bins=new Float64Array(nb*4),seen=new Uint8Array(nl);
 for(let i=0;i<tasks.length;i+=5){const l=tasks[i];if(l>=nl)continue;if(!seen[l]||rank(tasks[i+3])>rank(status[l])){status[l]=tasks[i+3];seen[l]=1}}
 for(let l=0;l<nl;l++){keep[l]=matches(status[l],filter)?1:0;for(let f=0;f<4;f++)if(matches(status[l],f))counts[f]++}
 if(nb>0&&until>since){const w=(until-since)/nb;for(let i=0;i<tasks.length;i+=5){const l=tasks[i];if(l>=nl||!keep[l]||tasks[i+1]<since||tasks[i+1]>until)continue;let b=Math.floor((tasks[i+1]-since)/w);if(b>=nb)b=nb-1;bins[b*4+Math.min(3,tasks[i+3])]++}}
 return {status,keep,counts,bins}}
function unpack(o,nl,nb){return {status:o.slice(0,nl),keep:o.slice(nl,2*nl),counts:o.slice(2*nl,2*nl+4),bins:o.slice(2*nl+4,2*nl+4+4*nb)}}
function wasmEngine(bytes){
 const x=new WebAssembly.Instance(new WebAssembly.Module(bytes),{}).exports;
 return {name:'wasm',run(nl,tasks,since,until,filter,nb){
  const ol=x.out_len(nl,nb),tp=x.alloc(Math.max(8,tasks.length*8)),op=x.alloc(ol*8);
  new Float64Array(x.memory.buffer,tp,tasks.length).set(tasks);
  x.compute(nl,tp,tasks.length/5,since,until,filter,nb,op);
  const out=new Float64Array(x.memory.buffer,op,ol).slice();x.dealloc(tp,Math.max(8,tasks.length*8));x.dealloc(op,ol*8);
  return unpack(out,nl,nb)}}}
function engine(b64){try{if(typeof WebAssembly==='undefined')throw 0;const bin=typeof Buffer!=='undefined'?Uint8Array.from(Buffer.from(b64,'base64')):Uint8Array.from(atob(b64),c=>c.charCodeAt(0));return wasmEngine(bin)}catch(e){return {name:'js',run:jsRun}}}
/* ---- data: amendments grouped by jurisdiction ---- */
const DAY=86400000;
const dayOf=v=>{if(typeof v==='number')return v>1000&&v<3000?Date.UTC(v,0,1)/DAY:NaN;const m=/^(\d{4})(?:-(\d{2})-(\d{2}))?/.exec(String(v==null?'':v));return m?Date.UTC(+m[1],m[2]?m[2]-1:0,m[3]?+m[3]:1)/DAY:NaN};
/* a lane is a jurisdiction and its code book: US-CO crs, US-TX tax */
const laneOf=id=>{const m=/^event:stat:([^/:]+)(?:\/([^/:]+))?/.exec(String(id));return m?(m[2]?m[1]+' '+m[2]:m[1]):null};
const dateOf=r=>{const d=dayOf(r.w);if(Number.isFinite(d))return d;const m=/:(\d{4}(?:-\d{2}-\d{2})?)$/.exec(String(r.id));return m?dayOf(m[1]):NaN};
/* rows: {id, w, n, t}: an amendment, its date, how many decisions it outdated. A recent amendment that outdated decisions needs review. */
function buildBoard(rows,opts){opts=opts||{};const recent=opts.recent==null?365:opts.recent,maxLanes=opts.maxLanes||24;
 const items=[];let hi=-Infinity;for(const r of rows){const d=dateOf(r),l=laneOf(r.id);if(Number.isFinite(d)&&l){items.push({id:r.id,lane:l,d,n:+r.n||0,text:r.t||r.id});if(d>hi)hi=d}}
 const by=new Map();for(const it of items){let a=by.get(it.lane);if(!a)by.set(it.lane,a={name:it.lane,n:0,need:0,count:0});a.count++;a.n+=it.n;if(it.n>0&&it.d>hi-recent)a.need++}
 const lanes=[...by.values()].sort((a,b)=>b.need-a.need||b.n-a.n||a.name.localeCompare(b.name)).slice(0,maxLanes);const idx=new Map(lanes.map((l,i)=>[l.name,i]));
 const tasks=items.filter(it=>idx.has(it.lane)).map(it=>({...it,li:idx.get(it.lane),status:it.n>0&&it.d>hi-recent?WAITING:it.d>hi-recent?RUNNING:DONE}));
 return {lanes,tasks,until:hi,recent}}
function pack(board,since){const a=new Float64Array(board.tasks.length*5);board.tasks.forEach((t,i)=>{a.set([t.li,t.d,t.d,t.status,t.n],i*5)});return a}
return {RUNNING,WAITING,DONE,FAILED,jsRun,engine,wasmEngine,buildBoard,pack,dayOf,laneOf,matches};
})();
if(typeof module!=='undefined')module.exports=Lanes;
