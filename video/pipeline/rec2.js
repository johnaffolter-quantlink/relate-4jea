// usage: node rec.js <app.html> <outdir> [W H]
const {chromium}=require('/opt/node-tools/node_modules/playwright');
const fs=require('fs');
const [,, APP, OUT, W0='1600', H0='900']=process.argv; const W=+W0,H=+H0;
const TERM=JSON.parse(fs.readFileSync(__dirname+'/term.json','utf8'));
const CSS=`
#vz-cur{position:fixed;left:0;top:0;width:26px;height:26px;z-index:2147483646;pointer-events:none;transition:transform .65s cubic-bezier(.65,0,.35,1);transform:translate(-100px,-100px);filter:drop-shadow(0 2px 3px rgba(0,0,0,.35))}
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
const T0=Date.now(); const marks=[];const mark=n=>marks.push([n,(Date.now()-T0)/1000]);const log=(s)=>console.log(((Date.now()-T0)/1000).toFixed(1),s);
const card=async(html,ms)=>{await p.evaluate(h=>{const c=document.getElementById('vz-card');c.innerHTML=h;c.classList.add('on')},html);await sleep(ms)};
const cardOff=async()=>{await p.evaluate(()=>document.getElementById('vz-card').classList.remove('on'));await sleep(700)};
const cap=async(t,s='')=>{await p.evaluate(([t,s])=>{const c=document.getElementById('vz-cap');c.innerHTML=t+(s?'<small>'+s+'</small>':'');c.classList.add('on')},[t,s]);await sleep(500)};
const capOff=async()=>{await p.evaluate(()=>document.getElementById('vz-cap').classList.remove('on'));await sleep(450)};
const moveTo=async(sel,dx=0,dy=0)=>{const l=p.locator(sel).first();await l.scrollIntoViewIfNeeded({timeout:8000});const bb=await l.boundingBox();const x=bb.x+bb.width/2+dx,y=bb.y+bb.height/2+dy;
 await p.evaluate(([x,y])=>{document.getElementById('vz-cur').style.transform=`translate(${x-4}px,${y-3}px)`},[x,y]);await sleep(720);return [x,y]};
const click=async(sel,opt={})=>{const [x,y]=await moveTo(sel);await p.evaluate(([x,y])=>{const r=document.getElementById('vz-rip');r.style.left=(x-7)+'px';r.style.top=(y-7)+'px';r.classList.remove('go');void r.offsetWidth;r.classList.add('go')},[x,y]);await sleep(150);await p.locator(sel).first().click(opt);await sleep(450)};
const typeIn=async(sel,txt)=>{await click(sel);await p.locator(sel).first().pressSequentially(txt,{delay:40});await sleep(500)};
const smooth=async(sel,block='center')=>{await p.evaluate(([s,b])=>document.querySelector(s)?.scrollIntoView({behavior:'smooth',block:b}),[sel,block]);await sleep(900)};
const tab=async(name)=>click(`[role=tab]:has-text("${name}"), button:text-is("${name}")`);
const terminal=async()=>{
 await p.evaluate(()=>{document.getElementById('vz-term').classList.add('on');document.getElementById('vz-cur').style.opacity=0});await sleep(700);
 for(const s of TERM){
  await p.evaluate(()=>{});
  const pre='#vz-term pre';
  await p.evaluate(([c])=>{document.querySelector('#vz-term pre').insertAdjacentHTML('beforeend','<span class="p">$ </span><span class="h" id="vz-typing"></span>')},[s.cmd]);
  for(let i=1;i<=s.cmd.length;i+=2){await p.evaluate(([t])=>{document.getElementById('vz-typing').textContent=t},[s.cmd.slice(0,i)]);await sleep(28)}
  await p.evaluate(([t])=>{const e=document.getElementById('vz-typing');e.textContent=t;e.removeAttribute('id');},[s.cmd]);
  await sleep(350);
  await p.evaluate(([o])=>{const pr=document.querySelector('#vz-term pre');pr.scrollTop=1e6;pr.insertAdjacentHTML('beforeend','\n<span class="o">'+o.map(x=>x.replace(/&/g,'&amp;').replace(/</g,'&lt;')).join('\n')+'</span>\n\n');pr.scrollTop=pr.scrollHeight},[s.out]);
  if(s.cmd.includes('why'))mark('term_a'); await sleep(1300); if(s.cmd.includes('why'))mark('term_b');
 }
 await sleep(1200);
};
const termOff=async()=>{await p.evaluate(()=>document.getElementById('vz-term').classList.remove('on'));await sleep(700)};


const rail=n=>click(`button[aria-label="${n}"]`);
const gear='button[aria-label*="etting" i]';
// S0 title
await card(`<div class="k">Relate · connected context</div><h1>Is what you relied on<br>still true?</h1><p>Every decision rests on something that can change.</p>`,3800);
await cardOff();
// S1 hook
await cap('220 of 654 court decisions rest on a statute amended after they were decided.','A vector search cannot see that. A graph can.');
await sleep(2400); await click('#fr-ok'); await capOff();
await cap('Show the decisions: every one that rests on an amended statute.');
await click('#cv-head-b'); await sleep(3000); await capOff(); log('hook');
// S2 rail + tour
await cap('One icon per view. New here? Take the tour.');
await click(gear); await sleep(800); await click('#tour-b0'); await sleep(2500);
await click('#tr-n'); await sleep(1800);
await click('#tr-x'); await sleep(600); await capOff(); log('tour');
// S2b front door + lenses
await rail('Overview');
await cap('Ask in plain words. The answer shows where it came from.');
await click('button:visible:has-text("What would break if")'); await sleep(3200);
await smooth('#door-q','start'); await sleep(1500); await capOff(); log('door');
await click('button:visible:text-is("overview")'); await sleep(600);
await cap('Law, finance, health: same question, same shape.');
await smooth('button[aria-label="Open the Finance lens"]','center'); await sleep(600);
await click('button[aria-label="Open the Finance lens"]'); await sleep(1900);
await rail('Overview'); await click('button:visible:text-is("overview")'); await click('button[aria-label="Open the Health (synthetic) lens"]'); await sleep(2400); await capOff(); log('lenses');
// S4 review
await rail('Review');
await cap('Review: every flag comes with its proof.','Only 24 of 291 law flags have amendment history behind them. The page says so.');
await sleep(2000); await capOff(); await click('button:has-text("All flags")'); await sleep(800);
await smooth('table','start'); mark('review_a'); await sleep(2400); mark('review_b'); log('review');
// S5 guides
await rail('Guides');
await cap('Guides: a law question, step by step, live.','Change the statute, press Run, read the answer.');
await sleep(2200); await capOff();
await click('#gd-all'); mark('guides_a'); await sleep(3200); mark('guides_b'); log('guides');
// S6 templates
await rail('Query lab');
await click('button:text-is("Templates")');
await cap('Templates: ask in words, then see the query behind the answer.');
await typeIn('#tp-ask','latest amendments'); await click('#tp-go'); await sleep(900);
await click('button:text-is("Tool call")'); await sleep(800);
await click('button:text-is("Code")'); await sleep(800);
await click('button:text-is("Cypher")'); await sleep(1000); await capOff();
await cap('Same question, run in this page, or on an HTTP query server.');
await moveTo('#tp-proto'); await p.selectOption('#tp-proto',{index:1}); await sleep(900);
await p.selectOption('#tp-proto',{index:0}); await sleep(300); await capOff();
await cap('Run it. The answer comes from the graph, in this tab.');
await click('#tp-run'); mark('tpl_a'); await sleep(2600); mark('tpl_b'); await capOff(); log('templates');
// S7 terminal
await cap('Local-first. One file. Agents get the same tools over MCP.');
await terminal(); await capOff();
await cap('Private copies per agent, one merge back. Deploy and plugins are in the repo.');
await sleep(3500); await capOff(); await termOff(); log('terminal');
// end
await card(`<div class="k">Relate · connected context</div><h1>Honest about its limits.<br>Local-first. Open source.</h1><p>github.com/johnaffolter-quantlink/relate-4jea</p><p style="font-size:22px;opacity:.5">Legal information, not legal advice.</p>`,4500);
log('end');
fs.writeFileSync(OUT+'/marks.json',JSON.stringify(marks));await ctx.close(); await b.close();
})().catch(e=>{console.error(e);process.exit(1)});
