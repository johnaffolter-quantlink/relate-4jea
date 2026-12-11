/* Landscape: the whole graph on one canvas, with three renderers behind one interface.
   Pure helpers first (run by tools/landscape_check.js in node), DOM renderers after.
   No database call happens while the pointer moves: positions, adjacency and the picking grid are in memory. */
const Landscape=(()=>{
const mulberry=a=>()=>{a|=0;a=a+0x6D2B79F5|0;let t=Math.imul(a^a>>>15,1|a);t=t+Math.imul(t^t>>>7,61|t)^t;return((t^t>>>14)>>>0)/4294967296};

/* ---------- capabilities and backend choice ---------- */
function detectCaps(env){
 const w=env.window||{},d=env.document,n=env.navigator||{};
 const probe=type=>{try{const c=d.createElement('canvas'),g=c.getContext(type);if(!g)return false;const x=g.getExtension&&g.getExtension('WEBGL_lose_context');if(x)x.loseContext();return true}catch(e){return false}};
 return {canvas2d:probe('2d'),webgl2:probe('webgl2'),webgl:probe('webgl'),webgpu:!!n.gpu,offscreen:typeof w.OffscreenCanvas==='function',
  workers:typeof w.Worker==='function'&&typeof w.Blob==='function',dpr:Math.min(w.devicePixelRatio||1,2),cores:n.hardwareConcurrency||2,memory:n.deviceMemory||null,
  reducedMotion:!!(w.matchMedia&&w.matchMedia('(prefers-reduced-motion: reduce)').matches)};
}
const BACKENDS=['webgl','canvas2d'];
/* auto: WebGL from 1,500 nodes up (below that Canvas 2D is as fast and has no download); a wanted backend that is missing falls back, never fails. */
function chooseBackend(caps,n,want){
 const ok={webgl:!!(caps.webgl2||caps.webgl),canvas2d:!!caps.canvas2d};
 if(BACKENDS.includes(want)&&ok[want])return want;
 if(ok.webgl&&n>=1500)return 'webgl';
 if(ok.canvas2d)return 'canvas2d';
 return ok.webgl?'webgl':'none';
}

/* ---------- force layout (Fruchterman-Reingold with a grid for repulsion) ---------- */
function layoutInit(n,es,seed,k){
 const r=mulberry(seed||7),R=Math.sqrt(n+1)*k*0.9,x=new Float32Array(n),y=new Float32Array(n);
 for(let i=0;i<n;i++){const a=r()*6.2832,d=Math.sqrt(r())*R;x[i]=Math.cos(a)*d;y[i]=Math.sin(a)*d}
 return {n,es,k,x,y,dx:new Float32Array(n),dy:new Float32Array(n),R,it:0};
}
function layoutStep(s,iters,total){
 const {n,es,k,x,y,dx,dy}=s,cs=k*3,cut2=cs*cs;
 for(let step=0;step<iters;step++){
  const temp=Math.max(0.5,(s.R*0.12)*(1-s.it/total));s.it++;
  let x0=1e9,y0=1e9,x1=-1e9,y1=-1e9;
  for(let i=0;i<n;i++){if(x[i]<x0)x0=x[i];if(x[i]>x1)x1=x[i];if(y[i]<y0)y0=y[i];if(y[i]>y1)y1=y[i]}
  const W=Math.max(1,Math.ceil((x1-x0)/cs)+1),H=Math.max(1,Math.ceil((y1-y0)/cs)+1),cnt=new Int32Array(W*H+1),cell=new Int32Array(n);
  for(let i=0;i<n;i++){const c=((x[i]-x0)/cs|0)+((y[i]-y0)/cs|0)*W;cell[i]=c;cnt[c+1]++}
  for(let c=0;c<W*H;c++)cnt[c+1]+=cnt[c];
  const fill=cnt.slice(0,W*H),items=new Int32Array(n);for(let i=0;i<n;i++)items[fill[cell[i]]++]=i;
  dx.fill(0);dy.fill(0);
  for(let i=0;i<n;i++){const cx=cell[i]%W,cy=(cell[i]/W)|0;
   for(let gy=Math.max(0,cy-1);gy<=Math.min(H-1,cy+1);gy++)for(let gx=Math.max(0,cx-1);gx<=Math.min(W-1,cx+1);gx++){const c=gx+gy*W;
    for(let p=cnt[c];p<cnt[c+1];p++){const j=items[p];if(j===i)continue;let ex=x[i]-x[j],ey=y[i]-y[j],d2=ex*ex+ey*ey;if(d2>=cut2)continue;if(d2<0.01){ex=(i-j)*0.01;ey=0.01;d2=ex*ex+ey*ey}
     const f=k*k/d2;dx[i]+=ex*f;dy[i]+=ey*f}}}
  for(let e=0;e<es.length;e+=2){const a=es[e],b=es[e+1];const ex=x[a]-x[b],ey=y[a]-y[b],d=Math.sqrt(ex*ex+ey*ey)+0.01,f=d/k;dx[a]-=ex*f;dy[a]-=ey*f;dx[b]+=ex*f;dy[b]+=ey*f}
  for(let i=0;i<n;i++){dx[i]-=x[i]*0.02;dy[i]-=y[i]*0.02;const m=Math.sqrt(dx[i]*dx[i]+dy[i]*dy[i])+1e-6,l=Math.min(m,temp)/m;x[i]+=dx[i]*l;y[i]+=dy[i]*l}
 }
 return s;
}
/* The worker is built from the same two functions, so the tests cover what the page runs. */
const workerSource=()=>`const mulberry=${mulberry};${layoutInit};${layoutStep};
onmessage=e=>{const m=e.data,s=layoutInit(m.n,m.es,m.seed,m.k),chunk=m.chunk||20;
 for(let done=0;done<m.iters;done+=chunk){layoutStep(s,Math.min(chunk,m.iters-done),m.iters);const x=s.x.slice(),y=s.y.slice();postMessage({x,y,iter:s.it,total:m.iters,done:s.it>=m.iters},[x.buffer,y.buffer])}}`;

/* ---------- picking grid ---------- */
function buildGrid(x,y,n,cs){
 let x0=1e9,y0=1e9,x1=-1e9,y1=-1e9;for(let i=0;i<n;i++){if(x[i]<x0)x0=x[i];if(x[i]>x1)x1=x[i];if(y[i]<y0)y0=y[i];if(y[i]>y1)y1=y[i]}
 if(!n){x0=y0=0;x1=y1=1}
 const W=Math.max(1,Math.ceil((x1-x0)/cs)+1),H=Math.max(1,Math.ceil((y1-y0)/cs)+1),start=new Int32Array(W*H+1),cell=new Int32Array(n);
 for(let i=0;i<n;i++){const c=((x[i]-x0)/cs|0)+((y[i]-y0)/cs|0)*W;cell[i]=c;start[c+1]++}
 for(let c=0;c<W*H;c++)start[c+1]+=start[c];
 const fill=start.slice(0,W*H),items=new Int32Array(n);for(let i=0;i<n;i++)items[fill[cell[i]]++]=i;
 return {cs,x0,y0,W,H,start,items,x,y,n,bbox:{x0,y0,x1,y1}};
}
function nearest(g,px,py,r){
 const cx0=Math.floor((px-r-g.x0)/g.cs),cx1=Math.floor((px+r-g.x0)/g.cs),cy0=Math.floor((py-r-g.y0)/g.cs),cy1=Math.floor((py+r-g.y0)/g.cs);let best=-1,bd=r*r;
 for(let cy=Math.max(0,cy0);cy<=Math.min(g.H-1,cy1);cy++)for(let cx=Math.max(0,cx0);cx<=Math.min(g.W-1,cx1);cx++){const c=cx+cy*g.W;
  for(let p=g.start[c];p<g.start[c+1];p++){const i=g.items[p],dx=g.x[i]-px,dy=g.y[i]-py,d=dx*dx+dy*dy;if(d<=bd){bd=d;best=i}}}
 return best;
}
function visit(g,x0,y0,x1,y1,fn){ // every node whose cell meets the box; the caller refines
 const cx0=Math.max(0,Math.floor((x0-g.x0)/g.cs)),cx1=Math.min(g.W-1,Math.floor((x1-g.x0)/g.cs)),cy0=Math.max(0,Math.floor((y0-g.y0)/g.cs)),cy1=Math.min(g.H-1,Math.floor((y1-g.y0)/g.cs));
 for(let cy=cy0;cy<=cy1;cy++)for(let cx=cx0;cx<=cx1;cx++){const c=cx+cy*g.W;for(let p=g.start[c];p<g.start[c+1];p++)fn(g.items[p])}
}

/* ---------- graph model: ids, edges, adjacency (CSR) ---------- */
function buildModel(nodes,links){
 const idx=new Map();nodes.forEach((nd,i)=>idx.set(nd.id,i));
 const ea=[],st=[],ty=[];
 for(const l of links){const a=idx.get(l.s),b=idx.get(l.d);if(a==null||b==null||a===b)continue;ea.push(a,b);st.push(l.st?1:0);ty.push(l.t)}
 const n=nodes.length,deg=new Int32Array(n+1);for(let e=0;e<ea.length;e++)deg[ea[e]+1]++;
 const es=Int32Array.from(ea),stale=Uint8Array.from(st),m=es.length/2,off=new Int32Array(n+1);
 for(let e=0;e<m;e++){off[es[2*e]+1]++;off[es[2*e+1]+1]++}for(let i=0;i<n;i++)off[i+1]+=off[i];
 const adj=new Int32Array(off[n]),pos=off.slice(0,n);
 for(let e=0;e<m;e++){const a=es[2*e],b=es[2*e+1];adj[pos[a]++]=b;adj[pos[b]++]=a}
 return {n,m,nodes,idx,es,stale,stored:stale.slice(),ehide:new Uint8Array(m),types:ty,off,adj,degree:i=>off[i+1]-off[i]};
}
const neighbors=(M,i)=>M.adj.subarray(M.off[i],M.off[i+1]);

/* ---------- view: world <-> screen ---------- */
const view=()=>({k:1,tx:0,ty:0,w:0,h:0});
const toScreen=(v,x,y)=>[x*v.k+v.tx,y*v.k+v.ty];
const toWorld=(v,sx,sy)=>[(sx-v.tx)/v.k,(sy-v.ty)/v.k];
function fitView(v,b,pad){const bw=Math.max(1,b.x1-b.x0),bh=Math.max(1,b.y1-b.y0);v.k=Math.max(0.02,Math.min((v.w-2*pad)/bw,(v.h-2*pad)/bh,8));v.tx=(v.w-(b.x0+b.x1)*v.k)/2;v.ty=(v.h-(b.y0+b.y1)*v.k)/2;return v}
function zoomAt(v,sx,sy,f){const nk=Math.max(0.02,Math.min(40,v.k*f)),r=nk/v.k;v.tx=sx-(sx-v.tx)*r;v.ty=sy-(sy-v.ty)*r;v.k=nk;return v}

/* ---------- selection store shared by every view ---------- */
function selectionStore(){
 const subs=new Set();let ids=new Set(),hover=null;
 const emit=why=>subs.forEach(f=>f(why));
 return {get ids(){return ids},get hover(){return hover},has:id=>ids.has(id),
  set(list){ids=new Set(list);emit('select')},toggle(id){ids=new Set(ids);ids.has(id)?ids.delete(id):ids.add(id);emit('select')},clear(){if(ids.size){ids=new Set();emit('select')}},
  setHover(id){if(id!==hover){hover=id;emit('hover')}},subscribe(f){subs.add(f);return()=>subs.delete(f)}};
}

/* ---------- state shared by the renderers ---------- */
/* st[i]: 0 normal, 1 dimmed, 2 neighbour or match, 3 selected, 4 hovered, 5 not yet existing at the as-of date, 6-8 impact hop 1-3 */
let stateVersion=0;
function nodeStates(M,sel,hover,match,fx){
 fx=fx||{};const D=fx.D==null?Infinity:fx.D,hop=fx.hop||null;
 const st=new Uint8Array(M.n),any=!!(sel.length||hover>=0||match||hop);st.hot=any;st.key=++stateVersion;
 if(any){st.fill(1);
  if(match)for(let i=0;i<M.n;i++)if(match[i])st[i]=2;
  const mark=i=>{for(const j of neighbors(M,i))if(st[j]<2)st[j]=2};
  if(!hop){for(const i of sel)mark(i);if(hover>=0)mark(hover)}
  if(hop)for(let i=0;i<M.n;i++)if(hop[i])st[i]=5+hop[i];
  for(const i of sel)st[i]=3;if(hover>=0&&st[hover]<3)st[hover]=4}
 if(M.wd&&D<Infinity)for(let i=0;i<M.n;i++)if(M.wd[i]>D){st[i]=5;st.hot=true}
 return st;
}
const nodeRadius=(M,i,k)=>Math.min(7,1.6+Math.sqrt(M.degree(i))*0.75)*Math.min(1.6,0.7+k*0.35);

/* ---------- labels (shared by both renderers) ---------- */
function drawOverlay(ctx,v,M,pos,st,hover,theme,dpr){
 ctx.setTransform(dpr,0,0,dpr,0,0);ctx.clearRect(0,0,v.w,v.h);
 const boxes=[],font='12px '+theme.font;ctx.font=font;ctx.textBaseline='middle';
 const label=(i,strong)=>{const [sx,sy]=toScreen(v,pos.x[i],pos.y[i]);if(sx<-20||sy<-20||sx>v.w+20||sy>v.h+20)return;
  let t=String(M.nodes[i].t);if(t.length>38)t=t.slice(0,37)+'…';const w=ctx.measureText(t).width+8,bx=sx+8,by=sy-9;
  for(const b of boxes)if(bx<b[2]&&bx+w>b[0]&&by<b[3]&&by+18>b[1])return;boxes.push([bx,by,bx+w,by+18]);
  ctx.fillStyle=theme.card;ctx.globalAlpha=0.88;ctx.fillRect(bx-2,by,w,18);ctx.globalAlpha=1;ctx.fillStyle=strong?theme.ink:theme.mute;ctx.fillText(t,bx+2,sy)};
 const sel=[],nb=[];for(let i=0;i<M.n;i++){if(st[i]===3)sel.push(i);else if(st[i]===2&&nb.length<400)nb.push(i)}
 ctx.lineWidth=2;
 for(const i of sel){const [sx,sy]=toScreen(v,pos.x[i],pos.y[i]);ctx.strokeStyle=theme.ink;ctx.beginPath();ctx.arc(sx,sy,nodeRadius(M,i,v.k)+4,0,6.2832);ctx.stroke()}
 if(hover>=0){const [sx,sy]=toScreen(v,pos.x[hover],pos.y[hover]);ctx.strokeStyle=theme.blue;ctx.beginPath();ctx.arc(sx,sy,nodeRadius(M,hover,v.k)+3,0,6.2832);ctx.stroke()}
 sel.forEach(i=>label(i,true));if(hover>=0)label(hover,true);
 nb.sort((a,b)=>M.degree(b)-M.degree(a));nb.slice(0,v.k>1.5?40:14).forEach(i=>label(i,false));
 if(!sel.length&&hover<0&&v.k>2.2){const vis=[];const [wx0,wy0]=toWorld(v,0,0),[wx1,wy1]=toWorld(v,v.w,v.h);visit(pos.grid,wx0,wy0,wx1,wy1,i=>{if(pos.x[i]>=wx0&&pos.x[i]<=wx1&&pos.y[i]>=wy0&&pos.y[i]<=wy1)vis.push(i)});
  vis.sort((a,b)=>M.degree(b)-M.degree(a));vis.slice(0,30).forEach(i=>label(i,false))}
 return boxes.length;
}

/* ---------- Canvas 2D renderer ---------- */
function createCanvas2D(canvas,overlay){
 const ctx=canvas.getContext('2d',{alpha:true});let dpr=1;
 return {name:'canvas2d',
  resize(w,h,d){dpr=d;canvas.width=Math.round(w*d);canvas.height=Math.round(h*d)},
  draw(v,M,pos,st,colors,theme){
   const t0=performance.now();ctx.setTransform(dpr,0,0,dpr,0,0);ctx.clearRect(0,0,v.w,v.h);
   const lo=0,hi=v.w,top=0,bot=v.h,xs=pos.x,ys=pos.y;let drawn=0,culled=0;
   const strokes=[[0,0.28,1],[1,0.95,1.6]],dimmed=[];
   for(const [kind,alpha,lw] of strokes){ctx.beginPath();let any=false;
    for(let e=0;e<M.m;e++){if((M.stale[e]===1)!==(kind===1))continue;const a=M.es[2*e],b=M.es[2*e+1];
     if(M.ehide[e]){culled++;continue}
     const ax=xs[a]*v.k+v.tx,ay=ys[a]*v.k+v.ty,bx=xs[b]*v.k+v.tx,by=ys[b]*v.k+v.ty;
     if((ax<lo&&bx<lo)||(ax>hi&&bx>hi)||(ay<top&&by<top)||(ay>bot&&by>bot)){culled++;continue}
     if(st.hot&&kind===0&&st[a]===1&&st[b]===1){culled++;continue}
     ctx.moveTo(ax,ay);ctx.lineTo(bx,by);drawn++;any=true}
    if(any){ctx.strokeStyle=kind===1?theme.red:theme.line;ctx.globalAlpha=st.hot&&kind===0?alpha*0.5:alpha;ctx.lineWidth=lw;ctx.stroke()}}
   if(st.hot){ctx.beginPath();for(let e=0;e<M.m;e++){const a=M.es[2*e],b=M.es[2*e+1];if(M.ehide[e]||st[a]===5||st[b]===5||(st[a]<3||st[a]>4)&&(st[b]<3||st[b]>4)&&!(st[a]===3||st[b]===3||st[a]===4||st[b]===4))continue;ctx.moveTo(xs[a]*v.k+v.tx,ys[a]*v.k+v.ty);ctx.lineTo(xs[b]*v.k+v.tx,ys[b]*v.k+v.ty)}ctx.strokeStyle=theme.ink;ctx.globalAlpha=0.8;ctx.lineWidth=1.6;ctx.stroke()}
   ctx.globalAlpha=1;
   // nodes: one fillStyle per colour and dim level, small ones as rectangles
   const buckets=new Map();let nd=0;
   const [wx0,wy0]=toWorld(v,-10,-10),[wx1,wy1]=toWorld(v,v.w+10,v.h+10);
   visit(pos.grid,wx0,wy0,wx1,wy1,i=>{const x=xs[i],y=ys[i];if(st[i]===5||x<wx0||x>wx1||y<wy0||y>wy1)return;const key=colors[i]*2+(st[i]===1?1:0);let b=buckets.get(key);if(!b)buckets.set(key,b=[]);b.push(i);nd++});
   for(const [key,list] of buckets){ctx.fillStyle=theme.domains[key>>1];ctx.globalAlpha=(key&1)?0.22:1;
    ctx.beginPath();for(const i of list){const r=nodeRadius(M,i,v.k),sx=xs[i]*v.k+v.tx,sy=ys[i]*v.k+v.ty;if(r<2.2){ctx.rect(sx-r,sy-r,2*r,2*r)}else{ctx.moveTo(sx+r,sy);ctx.arc(sx,sy,r,0,6.2832)}}ctx.fill()}
   ctx.globalAlpha=1;
   return {ms:performance.now()-t0,nodes:nd,edges:drawn,culled};
  },
  dispose(){canvas.width=canvas.height=0}};
}

/* ---------- WebGL renderer on three.js (loaded on demand) ---------- */
const POINT_VS=`attribute float aSize;attribute float aState;attribute vec3 aColor;uniform float uPx;varying vec3 vC;varying float vS;void main(){vC=aColor;vS=aState;gl_PointSize=aSize*uPx*((aState>2.5&&aState<4.5)?1.5:(aState>5.5?1.3:1.0));gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.0);}`;
const POINT_FS=`varying vec3 vC;varying float vS;void main(){vec2 p=gl_PointCoord-0.5;float d=length(p);if(d>0.5)discard;float a=(vS>0.5&&vS<1.5)?0.22:((vS>4.5&&vS<5.5)?0.0:1.0);float edge=smoothstep(0.5,0.42,d);gl_FragColor=vec4(vC,a*edge);}`;
const LINE_VS=`attribute vec4 aCol;varying vec4 vC;void main(){vC=aCol;gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.0);}`;
const LINE_FS=`varying vec4 vC;void main(){gl_FragColor=vC;}`;
function hex3(c){const m=/^#?([0-9a-f]{6})$/i.exec(c);if(!m)return [0.4,0.4,0.4];const n=parseInt(m[1],16);return [(n>>16&255)/255,(n>>8&255)/255,(n&255)/255]}
function createWebGL(THREE,canvas,M,pos,theme,colors){
 const renderer=new THREE.WebGLRenderer({canvas,antialias:true,alpha:true,powerPreference:'high-performance'});
 renderer.setClearColor(0x000000,0);const scene=new THREE.Scene(),cam=new THREE.OrthographicCamera(-1,1,1,-1,-10,10);cam.position.z=5;
 const n=M.n,P=new Float32Array(n*3),C=new Float32Array(n*3),S=new Float32Array(n),Z=new Float32Array(n),AS=new Float32Array(n);
 const setNodes=()=>{for(let i=0;i<n;i++){P[3*i]=pos.x[i];P[3*i+1]=-pos.y[i];const c=hex3(theme.domains[colors[i]]);C[3*i]=c[0];C[3*i+1]=c[1];C[3*i+2]=c[2]}};
 setNodes();
 const pg=new THREE.BufferGeometry();pg.setAttribute('position',new THREE.BufferAttribute(P,3));pg.setAttribute('aColor',new THREE.BufferAttribute(C,3));
 pg.setAttribute('aSize',new THREE.BufferAttribute(S,1));pg.setAttribute('aState',new THREE.BufferAttribute(AS,1));
 const pm=new THREE.ShaderMaterial({vertexShader:POINT_VS,fragmentShader:POINT_FS,transparent:true,depthTest:false,uniforms:{uPx:{value:1}}});
 const points=new THREE.Points(pg,pm);points.frustumCulled=false;points.renderOrder=2;
 const lineMesh=(rows,rgba)=>{const A=new Float32Array(rows.length*6),K=new Float32Array(rows.length*8);
  rows.forEach((e,j)=>{const a=M.es[2*e],b=M.es[2*e+1];A.set([pos.x[a],-pos.y[a],0,pos.x[b],-pos.y[b],0],j*6);K.set([...rgba,...rgba],j*8)});
  const g=new THREE.BufferGeometry();g.setAttribute('position',new THREE.BufferAttribute(A,3));g.setAttribute('aCol',new THREE.BufferAttribute(K,4));
  const m=new THREE.LineSegments(g,new THREE.ShaderMaterial({vertexShader:LINE_VS,fragmentShader:LINE_FS,transparent:true,depthTest:false}));m.frustumCulled=false;return m};
 let meshes=[];
 const build=()=>{const base=[],stale=[];for(let e=0;e<M.m;e++){if(M.ehide[e])continue;(M.stale[e]?stale:base).push(e)}
  meshes.forEach(m=>{scene.remove(m);m.geometry.dispose();m.material.dispose()});
  const l=hex3(theme.line),r=hex3(theme.red);meshes=[lineMesh(base,[...l,0.3]),lineMesh(stale,[...r,0.95])];meshes[0].renderOrder=0;meshes[1].renderOrder=1;meshes.forEach(m=>scene.add(m))};
 build();scene.add(points);
 let hot=null,lastHot=null,dpr=1;
 const setHot=(st)=>{if(hot){scene.remove(hot);hot.geometry.dispose();hot.material.dispose();hot=null}
  if(!st.hot)return;const rows=[];for(let e=0;e<M.m;e++){if(M.ehide[e])continue;const a=st[M.es[2*e]],b=st[M.es[2*e+1]];if((a>=3&&a<=4)||(b>=3&&b<=4))rows.push(e)};hot=lineMesh(rows,[...hex3(theme.ink),0.8]);hot.renderOrder=1.5;scene.add(hot)};
 let sig='';
 return {name:'webgl',gl:renderer,
  resize(w,h,d){dpr=d;renderer.setPixelRatio(d);renderer.setSize(w,h,false);pm.uniforms.uPx.value=d},
  draw(v,M2,pos2,st,colors2,theme2){
   const t0=performance.now();
   const s=st.hot+'|'+st.key;if(s!==sig){sig=s;for(let i=0;i<n;i++)AS[i]=st[i];pg.attributes.aState.needsUpdate=true;setHot(st)}
   for(let i=0;i<n;i++)S[i]=nodeRadius(M,i,v.k)*2;pg.attributes.aSize.needsUpdate=true;
   const cx=(v.w/2-v.tx)/v.k,cy=(v.h/2-v.ty)/v.k;cam.left=-v.w/2/v.k;cam.right=v.w/2/v.k;cam.top=v.h/2/v.k;cam.bottom=-v.h/2/v.k;cam.position.set(cx,-cy,5);cam.updateProjectionMatrix();
   renderer.render(scene,cam);
   return {ms:performance.now()-t0,nodes:n,edges:M.m,culled:0,gpu:renderer.info.render.calls};
  },
  recolor(){setNodes();pg.attributes.position.needsUpdate=true;pg.attributes.aColor.needsUpdate=true;build();sig=''},
  sync(){this.recolor()},
  edgesChanged(){build();sig=''},
  dispose(){meshes.forEach(m=>{m.geometry.dispose();m.material.dispose()});if(hot){hot.geometry.dispose();hot.material.dispose()}pg.dispose();pm.dispose();renderer.dispose();renderer.forceContextLoss()}};
}

/* ---------- time: as-of dates, staleness at a date, years ---------- */
const DAY=86400000;
function dayOf(v){if(v==null||v==='')return NaN;if(typeof v==='number')return v>1000&&v<3000?Date.UTC(v,0,1)/DAY:NaN;
 const m=/^(\d{4})(?:-(\d{2})-(\d{2}))?/.exec(String(v));if(!m)return NaN;const y=+m[1];if(y<1000||y>2999)return NaN;return Date.UTC(y,m[2]?m[2]-1:0,m[3]?+m[3]:1)/DAY}
const isoOf=d=>Number.isFinite(d)?new Date(d*DAY).toISOString().slice(0,10):'';
/* a decision rests on a statute: it is flagged from the first amendment of that statute after the decision date */
function buildTime(M){
 const wd=new Float64Array(M.n).fill(NaN);M.nodes.forEach((nd,i)=>{wd[i]=dayOf(nd.w)});
 const am=new Map();
 for(let e=0;e<M.m;e++)if(M.types[e]==='AMENDS'){const a=M.es[2*e],b=M.es[2*e+1];if(!isNaN(wd[a])){let l=am.get(b);if(!l)am.set(b,l=[]);l.push(wd[a])}}
 const sd=new Float64Array(M.m).fill(Infinity);let computed=0;
 for(let e=0;e<M.m;e++){if(M.types[e]!=='RESTS_ON')continue;const a=M.es[2*e],b=M.es[2*e+1];
  if(M.nodes[a].l==='Opinion'&&M.nodes[b].l==='Statute'&&!isNaN(wd[a])){let best=Infinity;const l=am.get(b);if(l)for(const d of l)if(d>wd[a]&&d<best)best=d;sd[e]=best;computed++}
  else if(M.stored[e])sd[e]=-Infinity}
 let lo=Infinity,hi=-Infinity;for(const d of wd)if(!isNaN(d)){if(d<lo)lo=d;if(d>hi)hi=d}
 M.wd=wd;M.sd=sd;M.range=[lo,hi];M.computed=computed;return M}
/* how well the date model reproduces the stored flags at one date (reported, never hidden) */
function agreement(M,D){let both=0,onlyModel=0,onlyStored=0,total=0;
 for(let e=0;e<M.m;e++){if(M.types[e]!=='RESTS_ON'||!Number.isFinite(M.sd[e])&&M.sd[e]!==Infinity)continue;const a=M.es[2*e],b=M.es[2*e+1];if(M.nodes[a].l!=='Opinion'||M.nodes[b].l!=='Statute')continue;
  total++;const m=M.sd[e]<Infinity&&M.sd[e]<=D,t=!!M.stored[e];if(m&&t)both++;else if(m)onlyModel++;else if(t)onlyStored++}
 return {total,both,onlyModel,onlyStored}}
function applyTime(M,D,showStale){for(let e=0;e<M.m;e++){const a=M.es[2*e],b=M.es[2*e+1];M.stale[e]=showStale&&M.sd[e]<Infinity&&M.sd[e]<=D?1:0;M.ehide[e]=(M.wd[a]>D||M.wd[b]>D)?1:0}return M}
/* per-node first flag day (Infinity when never) and per-node flagged-link count at D */
function flagDays(M){const f=new Float64Array(M.n).fill(Infinity);for(let e=0;e<M.m;e++){if(M.types[e]!=='RESTS_ON')continue;const a=M.es[2*e];if(M.sd[e]<f[a])f[a]=M.sd[e]}return f}
function staleCount(M,D){const c=new Int32Array(M.n);for(let e=0;e<M.m;e++)if(M.sd[e]<Infinity&&M.sd[e]<=D&&!M.ehide[e]){c[M.es[2*e]]++;c[M.es[2*e+1]]++}return c}
/* per year: dated nodes by group, and decisions flagged by the end of that year */
function yearBins(M,groupOf){
 const lo=M.range[0],hi=M.range[1];if(!Number.isFinite(lo))return {years:[],groups:{},flagged:[]};
 const y0=new Date(lo*DAY).getUTCFullYear(),y1=new Date(hi*DAY).getUTCFullYear(),n=y1-y0+1,groups={};
 for(let i=0;i<M.n;i++){if(isNaN(M.wd[i]))continue;const g=groupOf(M.nodes[i]);const y=new Date(M.wd[i]*DAY).getUTCFullYear()-y0;(groups[g]||(groups[g]=new Array(n).fill(0)))[y]++}
 const fd=flagDays(M),flagged=new Array(n).fill(0);for(let i=0;i<M.n;i++){const d=fd[i];if(Number.isFinite(d)){const y=new Date(Math.max(d,M.wd[i]||d)*DAY).getUTCFullYear()-y0;if(y>=0&&y<n)flagged[y]++}else if(d===-Infinity)flagged[0]++}
 for(let y=1;y<n;y++)flagged[y]+=flagged[y-1];
 return {years:Array.from({length:n},(_,i)=>y0+i),groups,flagged}}

/* ---------- impact: what a change reaches, hop by hop ---------- */
function affectsCSR(M){const n=M.n,f=[],t=[];
 for(let e=0;e<M.m;e++){const ty=M.types[e],a=M.es[2*e],b=M.es[2*e+1];if(ty==='AMENDS'||ty==='OUTDATES'){f.push(a);t.push(b)}else if(ty==='RESTS_ON'){f.push(b);t.push(a)}}
 const off=new Int32Array(n+1);for(const x of f)off[x+1]++;for(let i=0;i<n;i++)off[i+1]+=off[i];const adj=new Int32Array(f.length),pos=off.slice(0,n);f.forEach((x,k)=>{adj[pos[x]++]=t[k]});return {off,adj}}
function impact(M,src,depth,cap){
 const A=M.affects||(M.affects=affectsCSR(M)),hop=new Uint8Array(M.n),seen=new Uint8Array(M.n),by={};seen[src]=1;let front=[src],total=0;
 for(let h=1;h<=depth&&front.length;h++){const next=[];
  for(const u of front)for(let p=A.off[u];p<A.off[u+1];p++){const v=A.adj[p];if(seen[v])continue;seen[v]=1;if(total>=cap)continue;hop[v]=h;total++;by[M.nodes[v].l]=(by[M.nodes[v].l]||0)+1;next.push(v)}
  front=next}
 return {hop,total,by,truncated:total>=cap}}

/* ---------- colour modes: one palette per mode, legend included ---------- */
const KIND_COLORS=['#2f4a6b','#0f766e','#b45309','#6d28d9','#be185d','#0e7490','#6b7280'];
const AGE_COLORS=['#c7d7ee','#9db8e0','#6f96cf','#3f6fb5','#1f3f7a','#9aa3b2'];
const RISK_COLORS=['#9aa3b2','#d9a441','#d97706','#c2410c','#8e2a1e'];
function colorBy(M,mode,base,D){
 const colors=new Uint8Array(M.n);let palette,legend;
 if(mode==='kind'){const cnt={};M.nodes.forEach(n=>{cnt[n.l]=(cnt[n.l]||0)+1});const top=Object.keys(cnt).sort((a,b)=>cnt[b]-cnt[a]).slice(0,6);palette=KIND_COLORS.slice();
  M.nodes.forEach((n,i)=>{const k=top.indexOf(n.l);colors[i]=k<0?6:k});legend=[...top.map((k,i)=>({label:k,color:palette[i],count:cnt[k]})),{label:'other',color:palette[6],count:M.n-top.reduce((a,k)=>a+cnt[k],0)}]}
 else if(mode==='age'){const ds=[];for(let i=0;i<M.n;i++)if(!isNaN(M.wd[i]))ds.push(M.wd[i]);ds.sort((a,b)=>a-b);const cut=[1,2,3,4].map(q=>ds[Math.floor(ds.length*q/5)]);palette=AGE_COLORS.slice();const cnt=new Array(6).fill(0);
  for(let i=0;i<M.n;i++){const d=M.wd[i];const k=isNaN(d)?5:d<cut[0]?0:d<cut[1]?1:d<cut[2]?2:d<cut[3]?3:4;colors[i]=k;cnt[k]++}
  legend=palette.map((c,k)=>({label:k===5?'undated':(k===0?'before '+isoOf(cut[0]).slice(0,4):k===4?'since '+isoOf(cut[3]).slice(0,4):isoOf(cut[k-1]).slice(0,4)+' to '+isoOf(cut[k]).slice(0,4)),color:c,count:cnt[k]}))}
 else if(mode==='risk'){const sc=staleCount(M,D==null?Infinity:D);palette=RISK_COLORS.slice();const cnt=new Array(5).fill(0);
  for(let i=0;i<M.n;i++){const c=sc[i],k=c===0?0:c===1?1:c<5?2:c<10?3:4;colors[i]=k;cnt[k]++}
  legend=[['no flagged links'],['1 flagged link'],['2 to 4'],['5 to 9'],['10 or more']].map((l,k)=>({label:l[0],color:palette[k],count:cnt[k]}))}
 else{palette=base.slice();const names=['law','finance','health','assurance','geo','other'];const cnt=new Array(6).fill(0);
  M.nodes.forEach((n,i)=>{const k=names.indexOf(n.d);colors[i]=k<0?5:k;cnt[colors[i]]++});legend=names.map((l,k)=>({label:l,color:palette[k]||'#5d6b85',count:cnt[k]})).filter(x=>x.count)}
 return {colors,palette,legend}}

/* ---------- bindings: {{path|format}} in props, $each, $if; no eval ---------- */
function getPath(scope,path){
 let cur=scope;const parts=String(path).trim().replace(/\[(\d+)\]/g,'.$1').split('.').filter(Boolean);
 for(const k of parts){if(cur==null)return undefined;cur=cur[k]}return cur}
const FORMATS={
 number:v=>Number.isFinite(+v)?(+v).toLocaleString('en-US',{maximumFractionDigits:1}):String(v??''),
 pct:v=>Number.isFinite(+v)?Math.round(+v*100)+'%':'',
 date:v=>typeof v==='number'?isoOf(v):String(v??''),
 year:v=>typeof v==='number'?String(new Date(v*DAY).getUTCFullYear()):String(v??'').slice(0,4),
 upper:v=>String(v??'').toUpperCase(),
 title:v=>{const s=String(v??'');return s.charAt(0).toUpperCase()+s.slice(1)}};
function applyFormat(v,f){const [name,arg]=f.trim().split(':');
 if(name==='plural')return `${FORMATS.number(v)} ${+v===1?arg:(arg.endsWith('y')?arg.slice(0,-1)+'ies':arg+'s')}`;
 if(name==='trunc'){const s=String(v??''),n=+arg||40;return s.length>n?s.slice(0,n-1)+'…':s}
 if(name==='or')return v==null||v===''||Number.isNaN(v)?arg:v;
 return FORMATS[name]?FORMATS[name](v):v}
function bindString(s,scope,miss){
 const whole=/^\{\{([^{}]+)\}\}$/.exec(s);
 const one=expr=>{const [path,...fm]=expr.split('|');let v=path.trim().startsWith('!')?!getPath(scope,path.trim().slice(1)):getPath(scope,path);
  if(v===undefined&&miss)miss.push(path.trim());for(const f of fm)v=applyFormat(v,f);return v};
 if(whole&&!whole[1].includes('|'))return one(whole[1]);
 return s.replace(/\{\{([^{}]+)\}\}/g,(_,e)=>{const v=one(e);return v==null?'':String(v)})}
function bindValue(v,scope,miss){
 if(typeof v==='string')return v.includes('{{')?bindString(v,scope,miss):v;
 if(Array.isArray(v))return v.map(x=>bindValue(x,scope,miss));
 if(v&&typeof v==='object'){const o={};for(const k of Object.keys(v))o[k]=bindValue(v[k],scope,miss);return o}
 return v}
const truthy=(expr,scope)=>{const neg=expr.trim().startsWith('!'),v=getPath(scope,neg?expr.trim().slice(1):expr);const t=Array.isArray(v)?v.length>0:!!v;return neg?!t:t};
/* spec node -> concrete nodes. $if gates, $each repeats with $as (default row) and index */
function expand(node,scope,miss){
 if(!node||typeof node!=='object')return [];
 if(node.$if!==undefined&&!truthy(node.$if,scope))return [];
 if(node.$each!==undefined){const list=getPath(scope,node.$each)||[],as=node.$as||'row',base={...node};delete base.$each;delete base.$as;
  return list.flatMap((item,index)=>expand(base,{...scope,[as]:item,index},miss))}
 const out={type:node.type,props:bindValue(node.props||{},scope,miss)};
 if(node.children)out.children=node.children.flatMap(c=>expand(c,scope,miss));
 return [out]}
function expandSpec(node,scope,miss){const r=expand(node,scope,miss);return r.length===1?r[0]:{type:'Stack',props:{},children:r}}
/* static validation of a template against the component catalog (same rules as uiCheck, plus bindings) */
function validateSpec(node,catalog,path){
 path=path||'$';const bad=[];if(!node||typeof node!=='object'){return [path+': not a node']}
 const sp=catalog[node.type];if(!sp)return [path+': unknown type '+node.type];
 const p=node.props||{};for(const k of Object.keys(p))if(!(k in sp.props))bad.push(`${path}: unknown prop ${k}`);
 for(const [k,d] of Object.entries(sp.props)){const v=p[k];if(v==null){if(d.required&&!(node.$each&&false))bad.push(`${path}: missing ${k}`);continue}
  const bound=typeof v==='string'&&v.includes('{{');if(bound)continue;
  if(d.type==='string'&&typeof v!=='string')bad.push(`${path}: ${k} must be text`);else if(d.type==='array'&&!Array.isArray(v))bad.push(`${path}: ${k} must be a list`);else if(d.type==='enum'&&!d.values.includes(v))bad.push(`${path}: ${k} must be one of ${d.values.join(', ')}`)}
 if(!sp.slots.length&&(node.children||[]).length)bad.push(`${path}: ${node.type} takes no children`);
 (node.children||[]).forEach((c,i)=>bad.push(...validateSpec(c,catalog,`${path}.${node.type}[${i}]`)));return bad}
/* node ids a spec points at (literal refs only), for the graph copy of its bindings */
function refsOf(node,out){out=out||new Set();if(!node)return out;const p=node.props||{};if(typeof p.id==='string'&&!p.id.includes('{{')&&/^[a-z]+:/.test(p.id))out.add(p.id);(node.children||[]).forEach(c=>refsOf(c,out));return out}

/* ---------- $state: one small store that controls, canvas and panels all read ---------- */
function createState(defs,init){
 const vals={},subs=new Set();
 const ok=(d,v)=>d.type==='enum'?d.values.includes(v):d.type==='boolean'?typeof v==='boolean':d.type==='number'?Number.isFinite(v)&&(d.min==null||v>=d.min)&&(d.max==null||v<=d.max):d.type==='date'?Number.isFinite(v):true;
 for(const [k,d] of Object.entries(defs))vals[k]=init&&k in init&&ok(d,init[k])?init[k]:d.default;
 return {defs,get:k=>vals[k],all:()=>({...vals}),
  set(k,v){const d=defs[k];if(!d||!ok(d,v)||vals[k]===v)return false;vals[k]=v;subs.forEach(f=>f(k,v));return true},
  subscribe(f){subs.add(f);return()=>subs.delete(f)}}}

return {dayOf,isoOf,buildTime,agreement,applyTime,flagDays,staleCount,yearBins,impact,colorBy,getPath,bindValue,bindString,expand,expandSpec,validateSpec,refsOf,createState,detectCaps,chooseBackend,layoutInit,layoutStep,workerSource,buildGrid,nearest,visit,buildModel,neighbors,view,toScreen,toWorld,fitView,zoomAt,selectionStore,nodeStates,nodeRadius,drawOverlay,createCanvas2D,createWebGL,hex3,mulberry};
})();
if(typeof module!=='undefined')module.exports=Landscape;
