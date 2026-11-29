"""Loader helpers that keep TRex's client importable on new Pythons (D-017)."""

import sys

from trex_gui.adapter import trex_loader


def test_cgi_shim_only_when_missing(monkeypatch):
    monkeypatch.delitem(sys.modules, "cgi", raising=False)
    monkeypatch.setattr(trex_loader.importlib.util, "find_spec", lambda name: None)
    assert trex_loader._shim_removed_stdlib() == ["cgi"]
    assert sys.modules["cgi"].escape("<a & 'b'>") == "&lt;a &amp; 'b'&gt;"
    assert sys.modules["cgi"].escape('"x"', quote=True) == "&quot;x&quot;"
    assert trex_loader._shim_removed_stdlib() == []  # idempotent
    monkeypatch.delitem(sys.modules, "cgi")
