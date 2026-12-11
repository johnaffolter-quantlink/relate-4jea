"""The workspace layer: its pure core runs under Node, and the template is wired to inline it."""
import json, shutil, subprocess
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parents[1]
node = pytest.mark.skipif(shutil.which("node") is None, reason="needs node")


def run(js: str):
    r = subprocess.run(["node", "-e", f"const w=require('{ROOT}/explorer/workspace.js');(async()=>{{{js}}})()"], capture_output=True, text=True, timeout=30)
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
    out = run("""console.log(JSON.stringify(w.rankCommands([{label:'Query templates'},{label:'Review'},{label:'Preview pane'}],'rev').map(x=>x.label)))""")
    assert out == ["Review", "Preview pane"]


@node
def test_timeline_marks_after_decision():
    out = run("""const m=w.timelineModel([{id:'e',at:'2020-01-01',kind:'x'}],2018,2019);console.log(JSON.stringify({after:m.marks[0].after,seen:m.seen(2020)}))""")
    assert out == {"after": True, "seen": False}


@node
def test_lasso_selects_card_centres_inside_the_loop():
    out = run("""const rects={a:{x:0,y:0,w:10,h:10},b:{x:100,y:100,w:10,h:10},c:{x:20,y:0,w:10,h:10}};
    const poly=[[-5,-5],[40,-5],[40,20],[-5,20]];console.log(JSON.stringify([w.cardsInPolygon(rects,poly),w.pointInPolygon(1,1,[[0,0],[1,1]])]))""")
    assert out == [["a", "c"], False]


@node
def test_links_reject_self_and_repeats():
    out = run("""const l=[{a:'x',b:'y',t:'NOTE'}];console.log(JSON.stringify([w.addLink(l,'x','x','NOTE'),w.addLink(l,'x','y','NOTE'),w.addLink(l,'x','y','TRIGGERS').length]))""")
    assert out == [None, None, 2]


@node
def test_run_plan_follows_triggers_once_and_ends_on_cycles():
    out = run("""const l=[{a:'a',b:'b',t:'TRIGGERS'},{a:'b',b:'a',t:'TRIGGERS'},{a:'b',b:'c',t:'FEEDS'},{a:'a',b:'gone',t:'TRIGGERS'}];
    const has=i=>['a','b','c'].includes(i);console.log(JSON.stringify([w.planRun(l,['a'],has),w.planRun(l,['c'],has),w.triggerRoots(['a','b','c'],l)]))""")
    assert out == [["a", "b"], ["c"], ["c"]]


@node
def test_ungroup_keeps_groups_of_frozen_cards():
    out = run("""const g=[{id:1,ids:['a','b']},{id:2,ids:['c','d']}];console.log(JSON.stringify([w.ungroupIds(g,['a']).map(x=>x.id),w.ungroupIds(g,['a'],new Set(['a'])).map(x=>x.id)]))""")
    assert out == [[2], [1, 2]]
