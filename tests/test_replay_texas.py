import importlib.util
import os

ROOT = os.path.join(os.path.dirname(__file__), "..")
spec = importlib.util.spec_from_file_location("replay_texas", os.path.join(ROOT, "tools", "replay_texas.py"))
rt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rt)


def test_texas_replay_11_12_11_and_store_untouched():
    before = os.path.getmtime(rt.STORE)
    assert rt.replay() == [11, 12, 11, 1]
    assert os.path.getmtime(rt.STORE) == before


def test_replay_fails_when_the_cut_edge_is_wrong(monkeypatch):
    # planted defect: cut an edge that is not on the path, so the count stays 12
    monkeypatch.setattr(rt, "RULE", "rule:salestax-filing:US-TX")
    assert rt.replay() != [11, 12, 11, 1]
