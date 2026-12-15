// usage: node rec.js <app.html> <outdir> [W H]
const {chromium}=require('/opt/node-tools/node_modules/playwright');
const fs=require('fs');
const [,, APP, OUT, W0='1600', H0='900']=process.argv; const W=+W0,H=+H0;
const TERM=JSON.parse(fs.readFileSync(__dirname+'/term.json','utf8'));
const CSS=`
#vz-cur{position:fixed;left:0;top:0;width:26px;height:26px;z-index:2147483646;pointer-events:none;transition:transform .9s cubic-bezier(.65,0,.35,1);transform:translate(-100px,-100px);filter:drop-shadow(0 2px 3px rgba(0,0,0,.35))}
#vz-rip{position:fixed;z-index:2147483645;pointer-events:none;width:14px;height:14px;border-radius:50%;border:3px solid #2b6cb0;opacity:0}
#vz-rip.go{animation:vzr .6s ease-out}
@keyframes vzr{0%{opacity:.9;transform:scale(.4)}100%{opacity:0;transform:scale(3.2)}}
#vz-cap{position:fixed;left:50%;bottom:34px;transform:translate(-50%,30px);z-index:2147483644;max-width:1180px;background:rgba(18,18,16,.92);color:#fff;font:500 26px/1.35 Inter,system-ui,sans-serif;padding:16px 28px;border-radius:6px;opacity:0;transition:opacity .45s,transform .45s;text-align:center;pointer-events:none}
#vz-cap.on{opacity:1;transform:translate(-50%,0)}
#vz-cap small{display:block;font-weight:400;font-size:18px;opacity:.72;margin-top:4px}
#vz-card{position:fixed;inset:0;z-index:2147483647;background:#14130f;color:#f5f2ea;display:flex;flex-direction:column;align-items:center;justify-content:center;font-family:Inter,system-ui,sans-serif;opacity:0;transition:opacity .6s;pointer-events:none;text-align:center}
#vz-card.on{opacity:1;transition:none}
#vz-card h1{font:400 76px/1.1 'DejaVu Serif',Georgia,serif;margin:0 0 22px;max-width:1300px}
#vz-card p{font-size:28px;opacity:.78;margin:6px 0;max-width:1100px}
#vz-card .big{font:700 140px/1 Inter;color:#e8b04a;margin-bottom:6px}
#vz-card .k{letter-spacing:.2em;font-size:18px;text-transform:uppercase;opacity:.55;margin-bottom:28px}
#vz-term{position:fixed;inset:0;z-index:2147483643;background:#14130f;opacity:0;transition:opacity .5s;pointer-events:none;display:flex;align-items:center;justify-content:center}
#vz-term.on{opacity:1}
#vz-term pre{width:1320px;height:700px;margin:0;background:#1c1b17;border:1px solid #3a382f;border-radius:8px;padding:26px 30px;color:#e9e6dc;font:21px/1.5 'DejaVu Sans Mono',monospace;overflow:hidden;white-space:pre-wrap}
#vz-term .p{color:#7bc47f}#vz-term .o{color:#b9b5a6}#vz-term .h{color:#e8b04a}
`;
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
(async()=>{
const b=await chromium.launch({executablePath:'/usr/bin/google-chrome',args:['--no-sandbox','--force-device-scale-factor=1']});
const ctx=await b.newContext({viewport:{width:W,height:H},recordVideo:{dir:OUT,size:{width:W,height:H}}});
const p=await ctx.newPage();
await p.goto('file://'+APP);
await p.waitForSelector('#fr-ok',{timeout:90000});
await p.addStyleTag({content:CSS});
await p.evaluate(()=>{
 document.body.insertAdjacentHTML('beforeend',`<svg id="vz-cur" viewBox="0 0 24 24"><path d="M3 2l17 8-7 2-3 7z" fill="#111" stroke="#fff" stroke-width="1.5" stroke-linejoin="round"/></svg><div id="vz-rip"></div><div id="vz-cap"></div><div id="vz-card"></div><div id="vz-term"><pre></pre></div>`);
 // cover until scene 1
 const c=document.getElementById('vz-card'); c.className='on'; c.innerHTML='';
});
const T0=Date.now(); const log=(s)=>console.log(((Date.now()-T0)/1000).toFixed(1),s);
const card=async(html,ms)=>{await p.evaluate(h=>{const c=document.getElementById('vz-card');c.innerHTML=h;c.classList.add('on')},html);await sleep(ms)};
const cardOff=async()=>{await p.evaluate(()=>document.getElementById('vz-card').classList.remove('on'));await sleep(700)};
const cap=async(t,s='')=>{await p.evaluate(([t,s])=>{const c=document.getElementById('vz-cap');c.innerHTML=t+(s?'<small>'+s+'</small>':'');c.classList.add('on')},[t,s]);await sleep(500)};
const capOff=async()=>{await p.evaluate(()=>document.getElementById('vz-cap').classList.remove('on'));await sleep(450)};
const moveTo=async(sel,dx=0,dy=0)=>{const l=p.locator(sel).first();await l.scrollIntoViewIfNeeded({timeout:8000});const bb=await l.boundingBox();const x=bb.x+bb.width/2+dx,y=bb.y+bb.height/2+dy;
 await p.evaluate(([x,y])=>{document.getElementById('vz-cur').style.transform=`translate(${x-4}px,${y-3}px)`},[x,y]);await sleep(1000);return [x,y]};
const click=async(sel,opt={})=>{const [x,y]=await moveTo(sel);await p.evaluate(([x,y])=>{const r=document.getElementById('vz-rip');r.style.left=(x-7)+'px';r.style.top=(y-7)+'px';r.classList.remove('go');void r.offsetWidth;r.classList.add('go')},[x,y]);await sleep(150);await p.locator(sel).first().click(opt);await sleep(700)};
const typeIn=async(sel,txt)=>{await click(sel);await p.locator(sel).first().pressSequentially(txt,{delay:70});await sleep(500)};
const smooth=async(sel,block='center')=>{await p.evaluate(([s,b])=>document.querySelector(s)?.scrollIntoView({behavior:'smooth',block:b}),[sel,block]);await sleep(900)};
const tab=async(name)=>click(`[role=tab]:has-text("${name}"), button:text-is("${name}")`);
const terminal=async()=>{
 await p.evaluate(()=>document.getElementById('vz-term').classList.add('on'));await sleep(700);
 for(const s of TERM){
  await p.evaluate(()=>{});
  const pre='#vz-term pre';
  await p.evaluate(([c])=>{document.querySelector('#vz-term pre').insertAdjacentHTML('beforeend','<span class="p">$ </span><span class="h" id="vz-typing"></span>')},[s.cmd]);
  for(let i=1;i<=s.cmd.length;i+=2){await p.evaluate(([t])=>{document.getElementById('vz-typing').textContent=t},[s.cmd.slice(0,i)]);await sleep(28)}
  await p.evaluate(([t])=>{const e=document.getElementById('vz-typing');e.textContent=t;e.removeAttribute('id');},[s.cmd]);
  await sleep(350);
  await p.evaluate(([o])=>{const pr=document.querySelector('#vz-term pre');pr.insertAdjacentHTML('beforeend','\n<span class="o">'+o.map(x=>x.replace(/&/g,'&amp;').replace(/</g,'&lt;')).join('\n')+'</span>\n\n')},[s.out]);
  await sleep(1300);
 }
 await sleep(1200);
};
const termOff=async()=>{await p.evaluate(()=>document.getElementById('vz-term').classList.remove('on'));await sleep(700)};

// ---- S0 title
await card(`<div class="k">Relate · connected context</div><h1>Is what you relied on<br>still true?</h1><p>Every decision rests on something that can change.</p>`,3800);
// ---- S1 hook
await cardOff();
await cap('220 of 654 court decisions rest on a statute amended after they were decided.','A vector search cannot see that. A graph can.');
await sleep(2500);
await click('#fr-ok'); log('canvas');
await capOff();
await cap('Show the decisions: every one that rests on an amended statute.');
await click('#cv-head-b'); await sleep(3000); await capOff();
await cap('Search a statute. The decisions that rest on it appear.');
// The decisions that rest on it appear.');
await typeIn('#cv-q','5-12-102'); await p.keyboard.press('Enter'); await sleep(2500);
await capOff();
await cap('Everything on this page runs in the browser. No server. Works offline.');
await sleep(2800); await capOff();
// explain toggle
await cap('Use it first. Turn on Explain only when you want the why.');
await click('#explain'); await sleep(3800);
await click('#explain'); await sleep(900); await capOff();
// ---- S2 query lab
log('lab');
await click('[role=tab][aria-label="Query lab"], button[aria-label="Query lab"]');
await cap('654 decisions, 1,079 statutes, 606 dated amendments. One Relate file.');
await sleep(2200);
await click('button:visible:text-matches("Open the query|Run query")'); await sleep(2500); await capOff();
// ---- S3 review
log('review');
await click('[aria-label="Review"]');
await cap('Ask what to review first. Every flag comes with its proof.','Only 24 of 291 law flags have amendment history behind them. The page says so.');
await sleep(2500);
await click('button:has-text("All flags")'); await sleep(1500);
await smooth('table','start'); await sleep(2500); await capOff();
// ---- S4 ask lenses
log('ask');
await click('[aria-label="Ask"]');
await cap('Same shape in tax and in health: one relationship, RESTS_ON.');
await click('button:text-is("Finance")'); await sleep(2200);
await click('button:text-is("Health (synthetic)")'); await sleep(2500);
await capOff();
// ---- S5 terminal
log('terminal');
await cap('Local-first. One file. Agents get the same tools over MCP.');
await terminal(); await capOff();
await cap('Each agent works in its own private copy. One merge brings decisions back,','disputes surfaced, with a script for a shared Neo4j layer.');
await sleep(3500); await capOff();
await termOff();
// ---- S6 end
await card(`<div class="k">Relate · connected context</div><h1>Honest about its limits.<br>Local-first. Open source.</h1><p>github.com/johnaffolter-quantlink/relate-4jea</p><p style="font-size:22px;opacity:.5">Legal information, not legal advice.</p>`,4500);
log('end');
await ctx.close(); await b.close();
})().catch(e=>{console.error(e);process.exit(1)});
