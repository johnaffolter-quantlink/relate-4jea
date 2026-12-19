"""The workspace document: merges without conflicts, undoes, exports and imports, and stays in step between tabs."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
node = pytest.mark.skipif(shutil.which("node") is None, reason="needs node")


def run(js: str):
    pre = f"const d=require('{ROOT}/explorer/workspace_doc.js');const w=require('{ROOT}/explorer/workspace.js');"
    r = subprocess.run(["node", "-e", f"{pre}(async()=>{{{js}}})()"], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_placeholder_and_export_are_wired():
    assert "__WORKSPACE_DOC_JS__" in (ROOT / "explorer/wasm_template.html").read_text()
    assert "__WORKSPACE_DOC_JS__" in (ROOT / "src/sovctx/export.py").read_text()


@node
def test_different_fields_of_one_block_both_survive():
    out = run("""const a=d.newDoc('a'),b=d.newDoc('b');d.setFields(a,'k1',{x:1,title:'t'});d.merge(b,d.decode(d.encode(a),'b'));
    d.setFields(a,'k1',{x:9});d.setFields(b,'k1',{title:'renamed'});d.merge(a,d.decode(d.encode(b),'a'));d.merge(b,d.decode(d.encode(a),'b'));
    console.log(JSON.stringify([d.projectSpec(a),d.projectSpec(b)]))""")
    assert out[0] == out[1] and out[0][0]["x"] == 9 and out[0][0]["title"] == "renamed"


@node
def test_merge_is_commutative_and_idempotent():
    out = run("""const mk=(s,v)=>{const x=d.newDoc(s);d.setFields(x,'k',{v});return x};const A=mk('a',1),B=mk('b',2),C=mk('c',3);
    const f=(...o)=>{const r=d.newDoc('z');for(const x of o)d.merge(r,d.decode(d.encode(x),'z'));return JSON.stringify(d.projectSpec(r))};
    console.log(JSON.stringify([f(A,B,C)===f(C,B,A),f(A,B)===f(A,B,A,B),d.projectSpec(d.merge(d.newDoc('z'),d.decode(d.encode(A),'z')))[0].v]))""")
    assert out == [True, True, 1]


@node
def test_concurrent_same_field_picks_one_winner_everywhere():
    out = run("""const a=d.newDoc('a'),b=d.newDoc('b');d.setFields(a,'k',{v:'from a'});d.setFields(b,'k',{v:'from b'});
    const ea=d.decode(d.encode(a),'x'),eb=d.decode(d.encode(b),'x');d.merge(a,eb);d.merge(b,ea);
    console.log(JSON.stringify([d.projectSpec(a)[0].v===d.projectSpec(b)[0].v]))""")
    assert out == [True]


@node
def test_undo_redo_and_a_later_edit_beats_removal():
    out = run("""const a=d.newDoc('a');d.setFields(a,'k',{v:1});d.setFields(a,'k',{v:2});d.undo(a);const afterUndo=d.projectSpec(a)[0].v;d.redo(a);const afterRedo=d.projectSpec(a)[0].v;
    d.removeBlock(a,'k');const gone=d.projectSpec(a).length;d.undo(a);const back=d.projectSpec(a).length;
    console.log(JSON.stringify([afterUndo,afterRedo,gone,back]))""")
    assert out == [1, 2, 0, 1]


@node
def test_sovws_round_trip_rejects_an_edited_disposition_and_warns_on_store_change():
    out = run("""const a=d.newDoc('a');d.setFields(a,'k',{type:'Table',z:1,query:{cypher:'MATCH (n) RETURN n LIMIT 5'}});
    const good=await w.makeReceipt({node:'n1',verdict:'confirmed',reason:'checked',evidence:{a:1},at:'t'});const bad={...good,id:'x2',reason:'edited'};
    d.addDisposition(a,good);d.addDisposition(a,bad);
    const text=d.exportSovws(a,{storeDigest:'sha256:aa'});
    const r=await d.importSovws(text,{site:'b',verify:w.verifyReceipt,storeDigest:'sha256:bb'});
    console.log(JSON.stringify({kept:Object.keys(r.doc.dispositions),rejected:r.rejected,warn:r.warnings.length,blocks:d.projectSpec(r.doc).length,problems:r.problems}))""")
    assert (
        out["rejected"] == ["x2"]
        and len(out["kept"]) == 1
        and out["warn"] == 1
        and out["blocks"] == 1
        and out["problems"] == []
    )


@node
def test_import_refuses_other_files_and_flags_unbounded_or_writing_queries():
    out = run("""const t=async s=>{try{await d.importSovws(s,{});return 'ok'}catch(e){return e.message}};
    const a=d.newDoc('a');d.setFields(a,'k',{query:{cypher:'MATCH (n) RETURN n'}});d.setFields(a,'j',{query:{cypher:'MATCH (n) DETACH DELETE n LIMIT 1'}});
    const r=await d.importSovws(d.exportSovws(a),{});
    console.log(JSON.stringify([await t('nope'),await t('{"schema":"other"}'),r.problems.length]))""")
    assert out[0].startswith("This file is not JSON") and out[1].startswith("Not a sovctx workspace") and out[2] == 2


@node
def test_two_tabs_stay_in_step_over_a_channel():
    out = run("""const mk=()=>({onmessage:null,peer:null,postMessage(m){const p=this.peer;if(p&&p.onmessage)p.onmessage({data:JSON.parse(JSON.stringify(m))})}});
    const c1=mk(),c2=mk();c1.peer=c2;c2.peer=c1;const a=d.newDoc('a'),b=d.newDoc('b');let seen=0;
    const A=d.attachChannel(a,c1,()=>{});const B=d.attachChannel(b,c2,()=>{seen++});
    d.setFields(a,'k',{v:1});A.send();d.setFields(b,'j',{v:2});B.send();
    console.log(JSON.stringify([d.projectSpec(a).length,d.projectSpec(b).length,seen>0]))""")
    assert out == [2, 2, True]
