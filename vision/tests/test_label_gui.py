"""The Tk labeler needs a display, so only its data contract is tested (tkinter is stubbed)."""

from __future__ import annotations

import importlib
import sys
import types

import pytest


@pytest.fixture()
def gui(monkeypatch):
    stub = types.ModuleType("tkinter")
    for name in ("filedialog", "messagebox", "simpledialog"):
        sub = types.ModuleType(f"tkinter.{name}")
        monkeypatch.setitem(sys.modules, f"tkinter.{name}", sub)
        setattr(stub, name, sub)
    stub.Tk = stub.Canvas = stub.Frame = stub.PhotoImage = object
    monkeypatch.setitem(sys.modules, "tkinter", stub)
    monkeypatch.delitem(sys.modules, "PIL.ImageTk", raising=False)
    monkeypatch.delitem(sys.modules, "snowmaking.label_gui", raising=False)
    try:
        return importlib.import_module("snowmaking.label_gui")
    except ImportError as exc:
        pytest.skip(f"Pillow's ImageTk needs a real tkinter here: {exc}")


def test_labels_record_who_reviewed_them(gui):
    labels = gui.ImageLabels(filename="f.jpg", roi_labels={"a": "snowmaking"}, reviewed_by="sam", reviewed_at="2026-12-07T12:00:00Z")
    data = labels.to_dict()
    assert data["reviewed_by"] == "sam" and data["reviewed_at"] == "2026-12-07T12:00:00Z"
    assert gui.ImageLabels.from_dict(data) == labels


def test_old_label_records_load_as_unreviewed(gui):
    labels = gui.ImageLabels.from_dict({"filename": "old.jpg", "roi_labels": {"a": "obscured"}})
    assert labels.reviewed_by is None and labels.reviewed_at is None


def test_labeler_no_longer_anchors_files_to_a_repo_root(gui):
    assert not hasattr(gui, "REPO_ROOT") and not hasattr(gui, "ROI_CONFIG_FILE")
