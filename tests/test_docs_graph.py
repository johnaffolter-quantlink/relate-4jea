import importlib.util
import os
import tempfile

spec = importlib.util.spec_from_file_location(
    "docs_graph", os.path.join(os.path.dirname(__file__), "..", "tools", "docs_graph.py")
)
dg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dg)


def test_every_doc_page_is_a_node_and_prerequisites_resolve():
    pages, sections, _ = dg.parse()
    files = {f for f in os.listdir(dg.DOCS) if f.endswith(".md")}
    assert set(pages) == files
    for pid, p in pages.items():
        for o in p["pre"] + p["rel"]:
            assert o in pages, f"{pid} points at missing {o}"


def test_build_counts():
    n, r, m = dg.build(os.path.join(tempfile.mkdtemp(), "d.rl"))
    assert n > 30 and r > 30 and m >= 5
