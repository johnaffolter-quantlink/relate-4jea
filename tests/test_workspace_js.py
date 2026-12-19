"""The workspace layer: its pure core runs under Node, and the template is wired to inline it."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
node = pytest.mark.skipif(shutil.which("node") is None, reason="needs node")


def run(js: str):
    r = subprocess.run(
        ["node", "-e", f"const w=require('{ROOT}/explorer/workspace.js');(async()=>{{{js}}})()"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_placeholder_and_export_are_wired():
    assert "__WORKSPACE_JS__" in (ROOT / "explorer/wasm_template.html").read_text()
    assert "__WORKSPACE_JS__" in (ROOT / "src/sovctx/export.py").read_text()


@node
def test_receipt_detects_any_edit():
    out = run("""const r=await w.makeReceipt({node:'a',verdict:'confirmed',reason:'why',evidence:{b:1,a:2},at:'t'});
    console.log(JSON.stringify({ok:await w.verifyReceipt(r),edited:await w.verifyReceipt({...r,reason:'other'}),ev:await w.verifyReceipt({...r,evidence:{a:3,b:1}})}))""")
    assert out == {"ok": True, "edited": False, "ev": False}


@node
def test_receipt_needs_reason_and_valid_verdict():
    out = run("""const t=async p=>{try{await w.makeReceipt(p);return 'made'}catch(e){return e.message}};
    console.log(JSON.stringify([await t({node:'a',verdict:'confirmed',reason:' '}),await t({node:'a',verdict:'maybe',reason:'x'})]))""")
    assert out[0].startswith("A reason") and out[1].startswith("Verdict")


@node
def test_palette_ranks_prefix_over_substring_and_keeps_order():
    out = run(
        """console.log(JSON.stringify(w.rankCommands([{label:'Query templates'},{label:'Review'},{label:'Preview pane'}],'rev').map(x=>x.label)))"""
    )
    assert out == ["Review", "Preview pane"]


@node
def test_timeline_marks_after_decision():
    out = run(
        """const m=w.timelineModel([{id:'e',at:'2020-01-01',kind:'x'}],2018,2019);console.log(JSON.stringify({after:m.marks[0].after,seen:m.seen(2020)}))"""
    )
    assert out == {"after": True, "seen": False}


@node
def test_lasso_selects_card_centres_inside_the_loop():
    out = run("""const rects={a:{x:0,y:0,w:10,h:10},b:{x:100,y:100,w:10,h:10},c:{x:20,y:0,w:10,h:10}};
    const poly=[[-5,-5],[40,-5],[40,20],[-5,20]];console.log(JSON.stringify([w.cardsInPolygon(rects,poly),w.pointInPolygon(1,1,[[0,0],[1,1]])]))""")
    assert out == [["a", "c"], False]


@node
def test_links_reject_self_and_repeats():
    out = run(
        """const l=[{a:'x',b:'y',t:'NOTE'}];console.log(JSON.stringify([w.addLink(l,'x','x','NOTE'),w.addLink(l,'x','y','NOTE'),w.addLink(l,'x','y','TRIGGERS').length]))"""
    )
    assert out == [None, None, 2]


@node
def test_run_plan_follows_triggers_once_and_ends_on_cycles():
    out = run("""const l=[{a:'a',b:'b',t:'TRIGGERS'},{a:'b',b:'a',t:'TRIGGERS'},{a:'b',b:'c',t:'FEEDS'},{a:'a',b:'gone',t:'TRIGGERS'}];
    const has=i=>['a','b','c'].includes(i);console.log(JSON.stringify([w.planRun(l,['a'],has),w.planRun(l,['c'],has),w.triggerRoots(['a','b','c'],l)]))""")
    assert out == [["a", "b"], ["c"], ["c"]]


@node
def test_ungroup_keeps_groups_of_frozen_cards():
    out = run(
        """const g=[{id:1,ids:['a','b']},{id:2,ids:['c','d']}];console.log(JSON.stringify([w.ungroupIds(g,['a']).map(x=>x.id),w.ungroupIds(g,['a'],new Set(['a'])).map(x=>x.id)]))"""
    )
    assert out == [[2], [1, 2]]


@node
def test_bindings_resolve_shape_and_fail_in_place():
    out = run("""const env={q:(id,p)=>{if(id==='bad')throw new Error('no query');return id==='n'?[{y:'1990',n:3},{y:'1991',n:9}]:[{d:365},{d:1095},{d:7300}]},
      state:n=>n==='s'?2000:null,ref:()=>null,label:(t,p)=>p?t+'s':t};
    const r=w.resolveSpec({type:'Stack',children:[
      {type:'Chart',props:{data:{$q:'n',as:'chart:y,n'}}},
      {type:'Kpis',props:{items:[{label:'peak',value:{$q:'n',as:'peak:y,n'}},{label:'median',value:{$tpl:'{{m}}y',with:{m:{$q:'d',as:'median:d',div:365,fixed:1}}}}]}},
      {type:'Text',props:{text:{$tpl:'{{y}} {{l}}',with:{y:{$state:'s'},l:{$label:'Opinion',plural:true}}}}},
      {type:'Callout',props:{text:{$q:'bad',as:'rows'}}},
      {type:'NodeRef',props:{id:{$ref:'selection'}}}]},env);
    console.log(JSON.stringify([r.children[0].props.data,r.children[1].props.items.map(i=>i.value),r.children[2].props.text,r.children[3].props.tone,r.children[3].props.text.slice(0,11),r.children[4].props.text]))""")
    assert out[0] == [{"label": "1990", "value": 3}, {"label": "1991", "value": 9}]
    assert out[1] == ["1991 (9)", "3.0y"]
    assert out[2] == "2000 Opinions"
    assert out[3] == "red" and out[4] == "Cannot draw"
    assert "Select a card first" in out[5]


@node
def test_shapes_and_unknown_bindings():
    out = run("""const rows=[{a:1,b:'x'},{a:5,b:'y'}];const bad=(()=>{try{w.resolveValue({$nope:1},{});return 'ok'}catch(e){return e.message}})();
    console.log(JSON.stringify([w.shapeRows(rows,'sum:a'),w.shapeRows(rows,'table:b,a',{strip:'x'}),w.shapeRows(rows,'join:a,b'),w.shapeRows([],'value:a'),w.shapeRows(rows,'countlt:a,2'),bad]))""")
    assert out == [6, [["", 1], ["y", 5]], "1 from x, 5 from y", None, 1, "unknown binding $nope"]


@node
def test_collect_and_pin():
    out = run("""const spec={type:'Stack',children:[{type:'Chart',props:{data:{$q:'q:a',as:'chart:y,n',params:{id:{$ref:'selection'}}}}},{type:'Text',props:{text:{$tpl:'{{y}}',with:{y:{$state:'asOf'}}}}}]};
    const b=w.collectBindings(spec).map(x=>x.kind+':'+x.target);const pinned=w.pinRefs(spec,{ref:()=>'node:1'});
    console.log(JSON.stringify([b,pinned.children[0].props.data.params.id,[...w.componentTypes(spec)].sort(),w.queryKinds('MATCH (o:Opinion)-[:X]->(s:Statute) RETURN o LIMIT 1')]))""")
    assert out[0] == ["query:q:a", "ref:selection", "template:{{y}}", "state:state:asOf"]
    assert out[1] == "node:1" and out[2] == ["Chart", "Stack", "Text"] and out[3] == ["Opinion", "Statute"]
