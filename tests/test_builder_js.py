"""The builder's layout and binding rules run under Node; the template is wired to inline the file."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
node = pytest.mark.skipif(shutil.which("node") is None, reason="needs node")


def run(js: str):
    r = subprocess.run(
        ["node", "-e", f"const B=require('{ROOT}/explorer/builder.js');{js}"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_placeholder_and_export_are_wired():
    assert "__BUILDER_JS__" in (ROOT / "explorer/wasm_template.html").read_text()
    assert "__BUILDER_JS__" in (ROOT / "src/sovctx/export.py").read_text()


@node
def test_settle_never_overlaps_and_stays_on_grid():
    out = run("""const a={id:'a',x:0,y:0,w:6,h:2},b={id:'b',x:3,y:0,w:6,h:2};const s=B.settle([a,b],b);
    console.log(JSON.stringify({y:s.y,clear:!B.overlap(a,s),wide:B.fit({id:'c',x:11,y:0,w:6,h:1}).x}))""")
    assert out == {"y": 2, "clear": True, "wide": 6}


@node
def test_align_distribute_and_match():
    out = run("""const bl=[{id:'a',x:0,y:0,w:2,h:1},{id:'b',x:3,y:2,w:2,h:1},{id:'c',x:10,y:4,w:2,h:1}];
    const l=B.align(bl,['a','b','c'],'left').map(b=>b.x),r=B.align(bl,['a','b','c'],'right').map(b=>b.x),d=B.distribute(bl,['a','b','c'],'h').map(b=>b.x),
    one=B.align(bl,['a'],'left'),w=B.matchSize([{...bl[0],w:5},bl[1]],['a','b'],'w').map(b=>b.w);
    console.log(JSON.stringify({l,r,d,noop:one===bl,w}))""")
    assert (
        out["l"] == [0, 0, 0]
        and out["r"] == [10, 10, 10]
        and out["d"] == [0, 5, 10]
        and out["noop"]
        and out["w"] == [5, 5]
    )


@node
def test_guides_name_what_lines_up():
    out = run(
        """const bl=[{id:'a',x:0,y:0,w:4,h:2},{id:'b',x:6,y:0,w:4,h:2}];console.log(JSON.stringify(B.guides(bl,bl[1]).map(g=>g.axis+':'+g.kind)))"""
    )
    assert "y:top" in out and "y:bottom" in out and not any(g.startswith("x:left") for g in out)


@node
def test_source_shapes_follow_the_columns():
    out = run(
        """const s={y:'2013',n:36};console.log(JSON.stringify({chart:B.suggestShape('chart',['y','n'],s),stat:B.suggestShape('stat',['y','n'],s),none:B.suggestShape('chart',['t'],{t:'x'}),fits:B.fitsSource(['t'],{t:'x'})}))"""
    )
    assert out["chart"] == {"as": "chart", "x": "y", "y": "n"} and out["stat"] == {"as": "value", "col": "n"}
    assert out["none"] is None and out["fits"] == ["stat", "table"]


@node
def test_block_spec_binds_through_the_graph_binding_syntax():
    out = run("""const b={...B.newBlock('stat'),src:{id:'q:amend_upto',params:{y:'$asOf'},shape:{as:'value',col:'n'}}};
    console.log(JSON.stringify(B.blockSpec(b).props.items[0].value))""")
    assert out == {"$q": "q:amend_upto", "as": "value:n", "params": {"y": {"$state": "asOf", "as": "text"}}}


@node
def test_validate_finds_broken_links_unbound_blocks_and_unknown_sources():
    out = run("""const d=B.newDoc();const p=d.pages[0];p.blocks=[{...B.newBlock('nav'),props:{label:'x',page:'gone'}},{...B.newBlock('chart'),src:{id:'q:nope',params:{},shape:{as:'chart',x:'a',y:'b'}}},B.newBlock('table')];
    console.log(JSON.stringify(B.validate(d,['q:headline']).map(x=>x.why)))""")
    assert len(out) == 3 and "does not exist" in out[0] and "not in the graph" in out[1] and "no data source" in out[2]


@node
def test_wires_cover_data_state_and_page_links():
    out = run("""const d=B.newDoc(),p2=B.newPage('Two');d.pages.push(p2);
    d.pages[0].blocks=[{...B.newBlock('range')},{...B.newBlock('nav'),props:{label:'n',page:p2.id}},{...B.newBlock('stat'),src:{id:'q:headline',params:{},shape:{as:'value',col:'flagged'}}}];
    console.log(JSON.stringify(B.wires(d).map(w=>w.kind).sort()))""")
    assert out == ["data", "page", "state"]


@node
def test_import_refuses_what_it_did_not_write():
    out = run("""const t=s=>{try{B.parseDoc(s);return 'ok'}catch(e){return e.message}};
    console.log(JSON.stringify([t('nope'),t('{"v":2,"pages":[]}'),t(JSON.stringify({v:1,pages:[{id:'p',name:'P',blocks:[{id:'z',type:'evil',x:0,y:0,w:1,h:1},{id:'k',type:'text',x:40,y:0,w:99,h:1,props:{}}]}]}))]))""")
    assert out[0].startswith("That is not") and out[1].startswith("This is not")


@node
def test_decision_request_matches_the_decisions_api_shape():
    out = run("""const mk=(kind,options)=>({...B.newBlock('decision'),props:{kind,question:'Is it stale?',options,model:'typesafe-ai/jev'}});
    const rows=[{id:'a'}];const t=f=>{try{return f()}catch(e){return e.message}};
    console.log(JSON.stringify({p:B.decisionRequest(mk('predicate',''),rows),c:B.decisionRequest(mk('choice','keep: still good\\nreview: check it'),rows).questions[0].choices,
     s:B.decisionRequest(mk('score','low\\nhigh'),rows).questions[0].levels,bad:t(()=>B.decisionRequest(mk('choice','one'),rows)),none:t(()=>B.decisionRequest({props:{kind:'predicate',question:' '}},rows))}))""")
    assert (
        out["p"]["questions"][0] == {"type": "predicate", "name": "decision", "instructions": "Is it stale?"}
        and out["p"]["input"] == '[{"id":"a"}]'
    )
    assert out["c"][0] == {"value": "keep", "description": "still good"} and out["s"] == [
        {"label": "low"},
        {"label": "high"},
    ]
    assert out["bad"].startswith("A choice needs") and out["none"].startswith("Write the question")


@node
def test_decision_answer_is_read_not_guessed():
    out = run("""const ok=B.decisionView(JSON.stringify({answers:[{type:'predicate',name:'refund',probability:0.98},{type:'choice',name:'r',choice:'billing',probabilities:{billing:1,shipping:0}},{type:'score',name:'q',score:2.97,probabilities:{'0':0,'3':0.98}}]}));
    const t=s=>{try{B.decisionView(s);return 'ok'}catch(e){return e.message}};
    console.log(JSON.stringify({texts:ok.map(a=>a.text),bad:[t('x'),t('{"answers":[]}'),t(JSON.stringify({answers:[{type:'box'}]}))]}))""")
    assert out["texts"] == ["98% yes", "billing", "score 2.97"] and all(m != "ok" for m in out["bad"])


@node
def test_auto_bind_fills_empty_blocks_and_skips_missing_sources():
    out = run("""const bl=[B.newBlock('stat'),B.newBlock('stat'),B.newBlock('chart'),B.newBlock('text')];
    const all=Object.values(B.PRESETS).flat().map(x=>x.id),a=B.autoBind(bl,all),b=B.autoBind(bl,['q:headline']);
    const kept=B.autoBind([{...bl[0],src:{id:'x'}}],all)[0].src.id;
    console.log(JSON.stringify({ids:a.map(x=>x.src&&x.src.id),cols:a.slice(0,2).map(x=>x.src.shape.col),few:b.map(x=>x.src&&x.src.id),kept}))""")
    assert out["ids"] == ["q:headline", "q:headline", "q:amend_upto", None] and out["cols"] == ["flagged", "total"]
    assert out["few"] == ["q:headline", "q:headline", None, None] and out["kept"] == "x"


@node
def test_gate_fails_closed():
    out = run("""const a=c=>JSON.stringify({answers:[{type:'choice',name:'decision',choice:c}]});
    console.log(JSON.stringify([B.gateStatus(a('clear')),B.gateStatus(a('caution')),B.gateStatus(a('Clear ')),B.gateStatus(''),B.gateStatus('{bad'),B.gateStatus('{"answers":[]}'),B.gateStatus(JSON.stringify({answers:[{type:'predicate',probability:1}]})),
      B.isGate({props:{kind:'choice',options:B.GATE_OPTIONS}}),B.isGate({props:{kind:'choice',options:'a\\nb'}})]))""")
    assert out == [
        "approved",
        "user-approval",
        "user-approval",
        "user-approval",
        "user-approval",
        "user-approval",
        "user-approval",
        True,
        False,
    ]


@node
def test_problems_list_errors_and_source_gaps():
    out = run("""const d=B.newDoc();d.pages[0].blocks=[{...B.newBlock('stat'),src:{id:'q:a',params:{},shape:{as:'value',col:'n'}}},{...B.newBlock('stat'),src:{id:'q:b',params:{},shape:{as:'value',col:'n'}}},B.newBlock('table')];
    const ok={hops:Object.fromEntries(B.HOPS.map(h=>[h[0],{ok:true,why:''}]))},bad={hops:{...ok.hops,unit:{ok:false,why:'no unit registered for lo'}}};
    const m=new Map([['q:a',ok],['q:b',bad]]);console.log(JSON.stringify(B.problems(d,m,['q:a','q:b']).map(x=>x.level)))""")
    assert out == ["error", "note"]


@node
def test_template_round_trip_keeps_layout_and_sources_and_never_overlaps():
    out = run("""const src={id:'q:headline',params:{},shape:{as:'value',col:'flagged'}};
    const bl=[{...B.newBlock('heading'),id:'h',x:2,y:3,w:8,h:1},{...B.newBlock('stat'),id:'s',x:2,y:4,w:3,h:2,src},{...B.newBlock('nav'),id:'n',x:6,y:4,w:3,h:1,props:{label:'go',page:'p-keep'}}];
    const t=B.makeTemplate(bl,['h','s','n'],' Header ');const page=[{...B.newBlock('table'),id:'t',x:0,y:0,w:12,h:3}];const add=B.placeTemplate(page,t);
    const ids=new Set(add.map(b=>b.id));
    console.log(JSON.stringify({name:t.name,origin:t.blocks.map(b=>[b.x,b.y]),nav:t.blocks[2].props.page,src:add[1].src.id,fresh:ids.size===3&&!bl.some(b=>ids.has(b.id)),
      clear:add.every(a=>!page.some(o=>B.overlap(a,o))),rel:[add[1].x-add[0].x,add[1].y-add[0].y],
      none:(()=>{try{B.makeTemplate(bl,[],'x')}catch(e){return e.message}})(),noname:(()=>{try{B.makeTemplate(bl,['h'],' ')}catch(e){return e.message}})()}))""")
    assert out["name"] == "Header" and out["origin"] == [[0, 0], [0, 1], [4, 1]] and out["nav"] == ""
    assert out["src"] == "q:headline" and out["fresh"] and out["clear"] and out["rel"] == [0, 1]
    assert out["none"].startswith("Select at least") and out["noname"].startswith("Give the template")


@node
def test_saved_templates_are_validated_on_read():
    out = run("""const good={id:'t-1',name:'A',blocks:[{type:'text',x:30,y:0,w:99,h:1,props:{}}]};
    console.log(JSON.stringify({ok:B.parseTemplates(JSON.stringify([good,{id:'t-2',name:'B',blocks:[{type:'evil'}]},{name:'no id',blocks:[]}])).map(t=>t.id),w:B.parseTemplates(JSON.stringify([good]))[0].blocks[0].w,bad:B.parseTemplates('nope'),obj:B.parseTemplates('{}')}))""")
    assert out == {"ok": ["t-1"], "w": 12, "bad": [], "obj": []}


@node
def test_filter_state_is_shared_across_pages_and_validated():
    out = run("""const d=B.newDoc();const p2=B.newPage('Two');d.pages.push(p2);
    const sel=(id,state)=>({...B.newBlock('filter'),id,props:{label:'S',state,options:'a\\nb\\n\\n c '}});
    const follow=(id,v)=>({...B.newBlock('stat'),id,src:{id:'q:by_statute',params:{id:v},shape:{as:'value',col:'n'}}});
    d.pages[0].blocks=[sel('f','statute')];p2.blocks=[follow('s','$statute')];
    const ok=B.validate(d,['q:by_statute']).map(x=>x.why);
    p2.blocks=[follow('s','$nowhere')];const bad=B.validate(d,['q:by_statute']).map(x=>x.why);
    d.pages[0].blocks=[sel('f','bad name')];p2.blocks=[];const nm=B.validate(d,[]).length;
    const spec=B.blockSpec(sel('f','statute'));const w=B.wires({pages:[{id:'p',blocks:[sel('f','statute')]}]});
    p2.blocks=[follow('s','$statute')];const bind=B.asBinding(p2.blocks[0].src).params.id;
    console.log(JSON.stringify({ok,bad,nm,type:spec.type,opts:spec.props.options,wire:w[0].kind+':'+w[0].state,names:B.stateNames({pages:[{blocks:[sel('f','statute'),sel('g','year')]}]}),bind}))""")
    assert out["ok"] == [] and len(out["bad"]) == 1 and "$nowhere" in out["bad"][0] and out["nm"] == 1
    assert out["type"] == "Select" and out["opts"] == ["a", "b", "c"] and out["wire"] == "state:statute"
    assert out["names"] == ["statute", "year"] and out["bind"] == {"$state": "statute", "as": "text"}


@node
def test_exported_html_is_static_escaped_and_keeps_page_links():
    out = run("""const d=B.newDoc();const p2=B.newPage('Two <b>');d.pages.push(p2);
    const nav={...B.newBlock('nav'),id:'n',props:{label:'Go',page:p2.id}},bad={...B.newBlock('nav'),id:'m',x:6,props:{label:'Lost',page:'nope'}};
    const dec={...B.newBlock('decision'),id:'d',y:2,props:{title:'T',kind:'predicate',question:'Q?',options:'',model:'m',answer:JSON.stringify({answers:[{type:'predicate',name:'a',probability:0.83}]})}};
    const sl={...B.newBlock('range'),id:'r',y:3};
    d.pages[0].blocks=[nav,bad,dec,sl,{...B.newBlock('heading'),id:'h',y:4,props:{text:'<img src=x onerror=alert(1)>'}}];p2.blocks=[];
    const specFor=b=>B.blockSpec(b);
    const h=B.toHtml(d,{title:'A & B',when:'now',state:n=>2001,specFor});
    console.log(JSON.stringify({script:/<script/i.test(h),img:h.includes('<img'),esc:h.includes('&lt;img src=x'),link:h.includes('href="#page-'+p2.id+'"'),lost:h.includes('link target missing'),
      dec:h.includes('83% yes'),sl:h.includes('<b>2001</b>'),title:h.includes('<title>A &amp; B</title>'),pages:(h.match(/<section class="page"/g)||[]).length,nav:h.includes('Two &lt;b&gt;')}))""")
    assert out == {
        "script": False,
        "img": False,
        "esc": True,
        "link": True,
        "lost": True,
        "dec": True,
        "sl": True,
        "title": True,
        "pages": 2,
        "nav": True,
    }


@node
def test_single_page_export_holds_only_that_page_and_says_what_it_left_out():
    out = run("""const d=B.newDoc();const p2=B.newPage('Two');d.pages.push(p2);
    d.pages[0].blocks=[{...B.newBlock('nav'),id:'n',props:{label:'Go',page:p2.id}},{...B.newBlock('heading'),id:'h',y:1,props:{text:'One'}}];p2.blocks=[{...B.newBlock('heading'),id:'k',props:{text:'Second page text'}}];
    const specFor=b=>B.blockSpec(b),st=()=>'';
    const one=B.toHtml(d,{only:d.pages[0].id,title:'One',state:st,specFor}),all=B.toHtml(d,{title:'All',state:st,specFor});
    console.log(JSON.stringify({pages:(one.match(/<section class="page"/g)||[]).length,left:one.includes('Second page text'),note:one.includes('on a page not in this export'),nav:one.includes('<nav'),allPages:(all.match(/<section class="page"/g)||[]).length,allLink:all.includes('href="#page-'+p2.id+'"'),
      none:(()=>{try{B.toHtml(d,{only:'zz',state:st,specFor})}catch(e){return e.message}})()}))""")
    assert out == {
        "pages": 1,
        "left": False,
        "note": True,
        "nav": False,
        "allPages": 2,
        "allLink": True,
        "none": "That page is not in this document.",
    }


@node
def test_plan_reads_steps_from_the_document_and_names_the_next_one():
    out = run("""const d=B.newDoc();d.pages[0].blocks=[];
    const ids=p=>p.steps.filter(s=>s.done).map(s=>s.id).join(',');const nx=p=>p.next&&p.next.id;
    const p0=B.plan(d,{},0);
    d.goal=' Show what changed ';d.pages[0].blocks=[{...B.newBlock('heading'),id:'h'},{...B.newBlock('stat'),id:'s'}];const p1=B.plan(d,{},0);
    d.pages[0].blocks[1].src={id:'q:a',params:{},shape:{as:'value',col:'n'}};const p2=B.plan(d,{},2);const p3=B.plan(d,{},0);const p4=B.plan(d,{previewed:true},0);const p5=B.plan(d,{previewed:true,exported:true},0);
    d.pages.push(B.newPage('Two'));const p6=B.plan(d,{previewed:true,exported:true},0);d.pages[0].blocks.push({...B.newBlock('nav'),id:'n',props:{label:'Go',page:d.pages[1].id}});const p7=B.plan(d,{},0);
    console.log(JSON.stringify({n0:nx(p0),n1:nx(p1),u1:p1.unbound,d1:ids(p1),n2:nx(p2),n3:nx(p3),n4:nx(p4),n5:nx(p5),total:p5.total,loose:p6.loose.length,l7:p7.loose.length,pages7:p7.steps.find(s=>s.id==='pages').done,opt:p5.steps.filter(s=>s.optional).map(s=>s.id)}))""")
    assert out == {
        "n0": "goal",
        "n1": "bind",
        "u1": ["s"],
        "d1": "goal,content,clean",
        "n2": "clean",
        "n3": "review",
        "n4": "ship",
        "n5": None,
        "total": 8,
        "loose": 1,
        "l7": 0,
        "pages7": True,
        "opt": ["control", "pages"],
    }


@node
def test_collisions_land_nearby_and_arrows_hop_over_neighbours():
    out = run("""const mk=(id,x,y,w,h)=>({id,x,y,w,h,type:'text',props:{}});
    // a tall column below would have sent the old rule far down; the nearest free spot is beside it
    const bl=[mk('a',0,0,6,2),mk('b',0,2,6,2),mk('c',0,4,6,2),mk('d',0,6,6,2),mk('e',0,8,6,2),mk('m',8,0,3,2)];
    const s=B.settle(bl,{...mk('m',0,0,3,2)});
    // slide right over a neighbour
    const row=[mk('p',0,0,3,1),mk('q',3,0,3,1)];const r=B.slide(row,['p'],1,0).find(b=>b.id==='p');
    const edge=B.slide([mk('p',9,0,3,1)],['p'],1,0)[0].x, top=B.slide([mk('p',0,0,3,1)],['p'],0,-1)[0].y;
    const grp=B.slide([mk('p',0,0,2,1),mk('q',2,0,2,1),mk('z',4,0,2,1)],['p','q'],1,0).map(b=>b.id+b.x).join(',');
    const rz=B.resize([mk('p',0,0,3,1),mk('q',3,0,3,1)],['p'],1,0)[0].w, rz2=B.resize([mk('p',0,0,3,1)],['p'],1,0)[0].w, rz3=B.resize([mk('p',0,0,12,1)],['p'],1,0)[0].w;
    console.log(JSON.stringify({sy:s.y,sx:s.x,clear:!bl.some(o=>o.id!=='m'&&B.overlap(s,o)),r:r.x,edge,top,grp,rz,rz2,rz3}))""")
    assert out["sy"] <= 1 and out["clear"] and out["r"] == 6
    assert out["edge"] == 9 and out["top"] == 0 and out["grp"] == "p6,q8,z4"
    assert out["rz"] == 3 and out["rz2"] == 4 and out["rz3"] == 12


def sg(js: str):
    pre = f"const G=require('{ROOT}/explorer/supergraph.js'),S=require('{ROOT}/ontology/supergraph.json');"
    r = subprocess.run(["node", "-e", pre + js], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


DOC = """const doc={goal:'g',pages:[{id:'p1',name:'One',blocks:[
{id:'f',type:'filter',props:{state:'statute',label:'S',options:''}},
{id:'c',type:'chart',props:{title:'T'},src:{id:'q:amend_by_statute',params:{id:'$statute'},shape:{as:'chart',x:'y',y:'n'}}},
{id:'n',type:'nav',props:{label:'Go',page:'p2'}},
{id:'z',type:'stat',props:{label:'Z'},src:{id:'q:gone',params:{},shape:{as:'value',col:'v'}}}]},{id:'p2',name:'Two',blocks:[]}]};"""


def test_supergraph_is_current_and_wired():
    r = subprocess.run(["python3", str(ROOT / "tools/gen_supergraph.py"), "--check"], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert "__SUPERGRAPH_JS__" in (ROOT / "explorer/wasm_template.html").read_text()
    assert "__SUPERGRAPH__" in (ROOT / "explorer/wasm_template.html").read_text()


@node
def test_supergraph_has_every_layer_and_edges_resolve():
    out = sg("""const g=G.build(S,null);const c=G.count(g);console.log(JSON.stringify({c,dangling:g.dangling.length,
    fn:[...g.nodes.values()].some(n=>n.layer==='function'&&n.lang==='js'),py:[...g.nodes.values()].some(n=>n.layer==='function'&&n.lang==='py')}))""")
    assert (
        out["c"]["file"] and out["c"]["function"] and out["c"]["schema"] and out["c"]["logic"] and out["c"]["doc"] == 0
    )
    assert out["dangling"] == 0 and out["fn"] and out["py"]


@node
def test_doc_joins_logic_schema_files_dynamically():
    out = sg(
        DOC
        + """const g=G.build(S,doc),ch=G.chain(g,'c');
    console.log(JSON.stringify({q:ch.logic.filter(n=>n.sub==='query').map(n=>n.id),st:ch.logic.filter(n=>n.sub==='state').map(n=>n.name),
    comp:ch.schema.filter(n=>n.sub==='component').map(n=>n.name),fields:ch.schema.filter(n=>n.sub==='field').map(n=>n.name).sort(),
    files:ch.files.map(f=>f.path),fnNames:G.reach(g,'doc:block:c').filter(n=>n.layer==='function').map(n=>n.name),drivers:ch.drivers.map(u=>u.id),fns:ch.functions>0}))"""
    )
    assert out["q"] == ["logic:q:amend_by_statute"] and out["st"] == ["$statute"] and out["comp"] == ["Chart"]
    assert out["fields"] == ["n", "y"] and "ontology/sources.json" in out["files"] and "uiRender" in out["fnNames"]
    assert out["drivers"] == ["doc:block:f"]  # the filter that sets $statute is joined to the chart that reads it


@node
def test_missing_query_is_dangling_not_dropped_and_edit_moves_the_join():
    out = sg(
        DOC
        + """const g=G.build(S,doc);const before=G.chain(g,'z').dangling.map(e=>e.d);
    doc.pages[0].blocks[3].src={id:'q:headline',params:{},shape:{as:'value',col:'total'}};const h=G.build(S,doc);
    console.log(JSON.stringify({before,after:G.chain(h,'z').dangling.length,bound:G.chain(h,'z').logic.map(n=>n.id)}))"""
    )
    assert "logic:q:gone" in out["before"] and out["after"] == 0 and "logic:q:headline" in out["bound"]


@node
def test_path_and_impact_cross_layers():
    out = sg(
        DOC
        + """const g=G.build(S,doc);const p=G.path(g,'doc:block:c','file:ontology/sources.json');
    const imp=G.impact(g,'logic:q:amend_by_statute').filter(n=>n.layer==='doc').map(n=>n.id);
    console.log(JSON.stringify({p,imp,none:G.path(g,'doc:block:c','nope')}))"""
    )
    assert (
        out["p"][0] == "doc:block:c"
        and out["p"][-1] == "file:ontology/sources.json"
        and "doc:block:c" in out["imp"]
        and out["none"] is None
    )


@node
def test_domains_align_blocks_kinds_and_packs():
    out = sg(
        DOC
        + """const g=G.build(S,doc),ds=G.domains(g),by=Object.fromEntries(ds.map(d=>[d.id.slice(7),d]));
    const ch=G.chain(g,'c').domains.map(d=>d.id);
    console.log(JSON.stringify({ids:Object.keys(by).sort(),cov:Object.fromEntries(ds.map(d=>[d.id.slice(7),d.coverage])),
    chart:ch.sort(),logicBlocks:by.logic.blocks.map(b=>b.id),fin:by.finance.records>0,re:by.real_estate.records>0,inn:by.innovation.records,
    finBlocks:by.finance.blocks.length}))"""
    )
    assert out["ids"] == [
        "finance",
        "health",
        "hypotheses",
        "innovation",
        "ip",
        "learning",
        "logic",
        "proofs",
        "real_estate",
        "rewards",
    ]
    assert (
        out["cov"]["real_estate"] == "partial"
        and out["cov"]["innovation"] == "declared"
        and out["cov"]["rewards"] == "declared"
    )
    assert out["inn"] == 0 and out["fin"] and out["re"]
    assert "domain:logic" in out["chart"]  # the chart reads Event, which law packs carry
    assert "doc:block:c" in out["logicBlocks"] and out["finBlocks"] >= 1  # Event is shared, so finance sees it too


def test_every_domain_kind_is_a_known_label():
    import re

    known = set(
        re.findall(r'"(\w+)",', (ROOT / "src/sovctx/queries.py").read_text().split("LABELS = [")[1].split("]")[0])
    )
    for f in (ROOT / "packs").glob("*/nodes.jsonl"):
        known |= {(json.loads(l).get("label") or "") for l in f.read_text().splitlines()}
    ont = (ROOT / "src/sovctx/schema_data/ontology.yaml").read_text()
    known |= set(re.findall(r"^  (\w+):$", ont, re.M))
    for d in json.loads((ROOT / "ontology/domains.json").read_text())["domains"]:
        assert d["coverage"] in {"data", "partial", "declared", "none"}
        assert not [k for k in d["kinds"] if k not in known], (d["id"], [k for k in d["kinds"] if k not in known])


@node
def test_trend_projection_is_a_labelled_average_with_an_honest_range():
    out = run("""const d=[10,20,30,40,50].map((v,i)=>({label:'y'+i,value:v}));
    const t=B.trendOf(d,3);console.log(JSON.stringify({t:{latest:t.latest,projected:t.projected,low:t.low,high:t.high,periods:t.periods,change:t.change},
    few:B.trendOf(d.slice(0,2),3),bad:B.trendOf([{label:'a',value:'x'},{label:'b',value:1},{label:'c',value:2}],3)}))""")
    assert out["t"] == {"latest": 50, "projected": 40, "low": 30, "high": 50, "periods": 3, "change": -0.2}
    assert out["few"] is None and out["bad"] is None  # too little or non-numeric history draws nothing


@node
def test_calendar_cell_label_keeps_the_part_that_tells_days_apart():
    out = run(
        """const L=B.cellLabel;console.log(JSON.stringify([L('statute:C.R.S. \u00a7 39-26-105'),L('statute:C.R.S. \u00a7 39-11-128'),L('Standup'),L('Quarterly planning review'),L(''),L(null),L('a:b')]))"""
    )
    assert out == ["\u2026105", "\u2026128", "\u2026ndup", "\u2026view", "", "", "b"]
    assert out[0] != out[1]  # two statutes no longer read alike
    assert out[4] == "" and out[5] == "" and out[6] == "b"  # empties and short titles are untouched
    assert all(len(x) <= 5 for x in out)  # nothing is wider than a cell holds


@node
def test_doc_block_shows_parts_links_and_backlinks_from_the_index():
    out = run("""B.setDocs({nodes:[
      {id:'file:s',kind:'openspec_spec',title:'s spec',path:'openspec/s.md',change:'c1',requirements:[{name:'A',scenarios:[{},{}]},{name:'B',scenarios:[{}]}]},
      {id:'file:t',kind:'openspec_tasks',title:'tasks',path:'t.md',tasks:{done:1,total:3}},
      {id:'file:k',kind:'schema',title:'k.json',path:'k.json',keys:['a','b']},{id:'change:c1',kind:'openspec_change',title:'c1',path:'openspec/c1'}],
      edges:[{from:'file:s',to:'change:c1',type:'part_of'},{from:'file:t',to:'file:s',type:'links_to'}]});
    const d=B.docOf('file:s'),blk={...B.newBlock('doc'),props:{title:'',element:'file:s'}};
    const doc=(el)=>({v:1,pages:[{id:'p',name:'P',blocks:[{...B.newBlock('doc'),props:{title:'',element:el}}]}]});
    console.log(JSON.stringify({d,t:B.docOf('file:t').parts,k:B.docOf('file:k').parts,ch:B.docOf('change:c1').linkedFrom,none:B.docOf('nope'),
      spec:B.blockSpec(blk,[],{}).children[0],needs:B.TYPES.doc.needs||null,
      empty:B.validate(doc(''),[]).map(x=>x.why),gone:B.validate(doc('file:zz'),[]).map(x=>x.why),ok:B.validate(doc('file:s'),[]),
      html:B.toHtml(doc('file:s'),{title:'x',when:'now',state:()=>2001,specFor:(b)=>B.blockSpec(b)}).includes('A <small>2 scenarios</small>'),opts:B.docOptions().map(o=>o[0])}))""")
    assert out["d"]["parts"] == [{"name": "A", "note": "2 scenarios"}, {"name": "B", "note": "1 scenario"}]
    assert out["d"]["kind"] == "OpenSpec spec" and out["d"]["links"] == [
        {"id": "change:c1", "title": "c1", "type": "part_of"}
    ]
    assert out["d"]["linkedFrom"] == [{"id": "file:t", "title": "tasks", "type": "links_to"}]
    assert out["t"] == [{"name": "Tasks", "note": "1 of 3 done"}] and [x["name"] for x in out["k"]] == ["a", "b"]
    assert out["ch"] == [{"id": "file:s", "title": "s spec", "type": "part_of"}] and out["none"] is None
    assert out["spec"] == {"type": "Doc", "props": {"title": "", "element": "file:s"}} and out["needs"] is None
    assert (
        out["empty"]
        and "no document" in out["empty"][0]
        and out["gone"]
        and "not in this build" in out["gone"][0]
        and out["ok"] == []
    )
    assert out["html"] and out["opts"] == [
        "change:c1",
        "file:s",
        "file:t",
        "file:k",
    ]  # options are sorted by kind label, then title


@node
def test_doc_block_agrees_with_the_real_index_and_the_spec_text():
    import re

    d = json.loads((ROOT / "ontology/doc-elements.json").read_text())
    spec = next(n for n in d["nodes"] if n["kind"] == "openspec_spec")
    text = (ROOT / spec["path"]).read_text()
    out = run("B.setDocs(" + json.dumps(d) + ");console.log(JSON.stringify(B.docOf(" + json.dumps(spec["id"]) + ")))")
    assert [p["name"] for p in out["parts"]] == re.findall(r"^### Requirement:\s*(.*)$", text, re.M)
    assert sum(int(p["note"].split()[0]) for p in out["parts"]) == len(re.findall(r"^#### Scenario:", text, re.M))
    assert (
        out["path"] == spec["path"] and out["linkedFrom"] == [] and out["links"][0]["id"] == "change:" + spec["change"]
    )


@node
def test_trend_leaves_out_an_unfinished_year_unless_asked_to_keep_it():
    out = run("""const d=[['2022',10],['2023',20],['2024',30],['2025',40],['2026',3]].map(([label,value])=>({label,value}));
    const skip=B.trendOf(d,3,{year:2026}),keep=B.trendOf(d,3,{year:2026,partial:'keep'}),past=B.trendOf(d,3,{year:2027}),
    two=B.trendOf(d.slice(2),3,{year:2026}),named=B.trendOf([['a',1],['b',2],['c',3],['d',9]].map(([label,value])=>({label,value})),3,{year:2026});
    const pick=(t)=>t&&({latest:t.latest,projected:t.projected,skipped:t.skipped,n:t.points.length});
    const blk={...B.newBlock('trend'),src:{id:'q:x',shape:{as:'chart',x:'y',y:'n'}}};
    console.log(JSON.stringify({skip:pick(skip),keep:pick(keep),past:pick(past),two,named:pick(named),def:B.TYPES.trend.props.partial,
      spec:B.blockSpec(blk,[],{}).children[0].props.partial,keepSpec:B.blockSpec({...blk,props:{...blk.props,partial:'keep'}},[],{}).children[0].props.partial,
      junk:B.blockSpec({...blk,props:{...blk.props,partial:'later'}},[],{}).children[0].props.partial}))""")
    assert out["skip"] == {
        "latest": 40,
        "projected": 30,
        "skipped": "2026",
        "n": 4,
    }  # 2026 is dropped, 2025 is the latest
    assert out["keep"] == {"latest": 3, "projected": 73 / 3, "skipped": None, "n": 5}
    assert out["past"]["skipped"] is None and out["past"]["latest"] == 3  # the year has ended by then
    assert out["two"] is None  # after leaving the part year out, two periods are too few to project
    assert (
        out["named"]["skipped"] is None and out["named"]["latest"] == 9
    )  # labels that are not years are never dropped
    assert out["def"] == "skip" and out["spec"] == "skip" and out["keepSpec"] == "keep" and out["junk"] == "skip"


@node
def test_trend_block_binds_like_a_chart_and_exports_its_numbers():
    out = run("""const b={...B.newBlock('trend'),src:{id:'q:x',shape:{as:'chart',x:'y',y:'n'}}};
    const spec=B.blockSpec(b,[],{});console.log(JSON.stringify({needs:B.TYPES.trend.needs,fits:B.fitsSource(['y','n'],{y:'a',n:1}),
    comp:spec.children[0].type,bind:spec.children[0].props.data.as,periods:spec.children[0].props.periods}))""")
    assert out == {
        "needs": "chart",
        "fits": ["stat", "chart", "trend", "table"],
        "comp": "Trend",
        "bind": "chart:y,n",
        "periods": 3,
    }


@node
def test_calendar_grid_matches_the_real_calendar_and_skips_bad_dates():
    out = run("""const ev=[{title:'a',start:'2026-06-01'},{title:'b',start:'2026-06-01'},{title:'c',start:'2026-06-04'},{title:'d',start:'2026-05-29'},{title:'bad',start:'soon'},{title:'e',start:'2026-02-10'}];
    const c=B.calendarOf(ev,'');const may=B.calendarOf(ev,'2026-05');
    console.log(JSON.stringify({ym:c.ym,label:c.label,count:c.count,prev:c.prev,next:c.next,lead:c.weeks[0].findIndex((x)=>x),first:c.weeks[0].find((x)=>x).items,
    cells:c.weeks.flat().filter((x)=>x).length,rows:c.weeks.length,mayPrev:may.prev,mayNext:may.next,none:B.calendarOf([{title:'x',start:'n/a'}],''),unknown:B.calendarOf(ev,'1999-01').ym}))""")
    # 1 June 2026 is a Monday, so the first cell is empty (Sunday) and the month has 30 days over 5 weeks
    assert out == {
        "ym": "2026-06",
        "label": "June 2026",
        "count": 3,
        "prev": "2026-05",
        "next": None,
        "lead": 1,
        "first": ["a", "b"],
        "cells": 30,
        "rows": 5,
        "mayPrev": "2026-02",
        "mayNext": "2026-06",
        "none": None,
        "unknown": "2026-06",
    }


@node
def test_calendar_block_needs_a_date_column_and_binds_to_the_calendar_form():
    out = run("""const cols=['id','at'],row={id:'statute:x',at:'2026-06-04'};
    const b={...B.newBlock('calendar'),src:{id:'q:amend_dates',shape:B.suggestShape('calendar',cols,row)}};
    const spec=B.blockSpec(b,[],{});
    console.log(JSON.stringify({needs:B.TYPES.calendar.needs,shape:b.src.shape,fits:B.fitsSource(cols,row),nodate:B.suggestShape('calendar',['a','n'],{a:'x',n:1}),
    bind:spec.children[0].props.events.as,comp:spec.children[0].type}))""")
    assert out == {
        "needs": "calendar",
        "shape": {"as": "calendar", "title": "id", "start": "at"},
        "fits": ["stat", "calendar", "table"],
        "nodate": None,
        "bind": "calendar:id,at",
        "comp": "Calendar",
    }


@node
def test_calendar_binding_form_resolves_rows_and_drops_undated_ones():
    r = subprocess.run(
        [
            "node",
            "-e",
            f"""const w=require('{ROOT}/explorer/workspace.js');
    console.log(JSON.stringify(w.shapeRows([{{id:'s1',at:'2026-06-04'}},{{id:'s2',at:null}},{{id:'s3',at:'2026-06-01T10:00'}}],'calendar:id,at')))""",
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout) == [{"title": "s1", "start": "2026-06-04"}, {"title": "s3", "start": "2026-06-01"}]
