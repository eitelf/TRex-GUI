"""Profile library (#15): static listing of TRex examples and custom folders."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from trex_gui.adapter import FakeTrexAdapter
from trex_gui.adapter.trex_loader import trex_examples_dir
from trex_gui.profiles import ProfileLibrary, analyze_python, default_sources
from trex_gui.service.api import BridgeSettings, create_app

BENCH_LIKE = '''
from trex_stl_lib.api import *
import argparse

class STLBench(object):
    """Benchmark profile.

    More text that is not part of the summary."""

    def get_streams(self, port_id, direction, tunables, **kwargs):
        parser = argparse.ArgumentParser()
        parser.add_argument('--size', type=int, default=64, help='packet size in bytes')
        parser.add_argument('--vm', type=str, default=None, choices=['var1', 'var2', 'random'])
        parser.add_argument("--src", required=True, help="source IP")
        parser.add_argument("-q", "--quiet", action="store_true")
        args = parser.parse_args(tunables)
        return []

def register():
    return STLBench()
'''

RAISES_ON_IMPORT = """# Profile that would kill the process if it were executed while listing
import sys
sys.exit(3)

def register():
    pass
"""


def test_analyze_python_reads_docs_and_tunables_without_running():
    is_profile, desc, tunables = analyze_python(BENCH_LIKE)
    assert is_profile
    assert desc == "Benchmark profile."
    t = {x.name: x for x in tunables}
    assert (t["size"].default, t["size"].type, t["size"].help) == (
        "64",
        "int",
        "packet size in bytes",
    )
    assert t["vm"].default is None and t["vm"].choices == ["var1", "var2", "random"]
    assert t["src"].required and t["src"].default is None
    assert "quiet" in t  # "-q", "--quiet": the long flag names it


def test_listing_never_executes_profiles(tmp_path: Path):
    (tmp_path / "exits.py").write_text(RAISES_ON_IMPORT, encoding="utf-8")
    cat = ProfileLibrary([("Custom", tmp_path)]).scan()  # would raise SystemExit if executed
    (p,) = cat.profiles
    assert p.description == "Profile that would kill the process if it were executed while listing"


def test_scan_sources_kinds_folders_and_helpers(tmp_path: Path):
    (tmp_path / "hlt").mkdir()
    (tmp_path / "bench.py").write_text(BENCH_LIKE, encoding="utf-8")
    (tmp_path / "hlt" / "x.py").write_text("def register():\n    pass\n", encoding="utf-8")
    (tmp_path / "helper.py").write_text("def util():\n    pass\n", encoding="utf-8")  # no register
    (tmp_path / "broken.py").write_text("def register(:\n", encoding="utf-8")  # syntax error
    (tmp_path / "cap.pcap").write_bytes(b"\xd4\xc3\xb2\xa1")
    (tmp_path / "prof.yaml").write_text("# YAML profile\n- name: s1\n", encoding="utf-8")
    (tmp_path / "notes.txt").write_text("ignored", encoding="utf-8")
    (tmp_path / "__pycache__").mkdir()
    (tmp_path / "__pycache__" / "bench.py").write_text(BENCH_LIKE, encoding="utf-8")

    cat = ProfileLibrary([("Lib", tmp_path), ("Missing", tmp_path / "nope")]).scan()
    names = {p.name: p for p in cat.profiles}
    assert set(names) == {"bench.py", "hlt/x.py", "cap.pcap", "prof.yaml"}
    assert names["hlt/x.py"].folder == "hlt" and names["bench.py"].folder == ""
    assert names["cap.pcap"].kind == "pcap" and names["prof.yaml"].description == "YAML profile"
    assert Path(names["bench.py"].path).is_absolute() or names["bench.py"].path.startswith(
        str(tmp_path)
    )
    src = {s.label: s for s in cat.sources}
    assert src["Lib"].count == 4 and src["Missing"].error == "folder not found"


def test_cache_follows_file_changes(tmp_path: Path):
    f = tmp_path / "p.py"
    f.write_text('"""Old."""\ndef register():\n    pass\n', encoding="utf-8")
    lib = ProfileLibrary([("L", tmp_path)])
    assert lib.scan().profiles[0].description == "Old."
    f.write_text('"""New text."""\ndef register():\n    pass\n', encoding="utf-8")
    assert lib.scan().profiles[0].description == "New text."


def test_examples_dir_found_in_release_and_export_layouts(tmp_path: Path):
    def make(root: Path, interactive: Path):
        (interactive / "trex" / "stl").mkdir(parents=True)
        (interactive / "trex" / "stl" / "api.py").write_text("", encoding="utf-8")
        (root / "external_libs").mkdir()
        (root / "stl").mkdir()
        (root / "astf").mkdir()

    release = tmp_path / "v3.08"
    make(release, release / "automation" / "trex_control_plane" / "interactive")
    assert trex_examples_dir(release) == release / "stl"
    export = tmp_path / "export"
    make(export, export / "interactive")
    assert trex_examples_dir(export).resolve() == (export / "stl").resolve()
    assert trex_examples_dir(tmp_path / "nothing") is None
    assert trex_examples_dir(release, kind="astf") == release / "astf"
    srcs = default_sources(release, [str(tmp_path)])
    assert [(s[0], s[2]) for s in srcs[:2]] == [
        ("TRex examples", "STL"),
        ("TRex ASTF examples", "ASTF"),
    ]
    assert srcs[2][0].startswith("Custom: ") and srcs[2][2] is None


def test_api_lists_profiles(tmp_path: Path):
    (tmp_path / "bench.py").write_text(BENCH_LIKE, encoding="utf-8")
    app = create_app(FakeTrexAdapter, BridgeSettings(profile_sources=[("TRex examples", tmp_path)]))
    with TestClient(app) as c:
        body = c.get("/api/profiles").json()
    assert body["sources"][0]["count"] == 1
    p = body["profiles"][0]
    assert p["name"] == "bench.py" and p["source"] == "TRex examples"
    assert {t["name"] for t in p["tunables"]} >= {"size", "vm", "src"}


def test_cli_profile_dirs_from_env(monkeypatch, tmp_path):
    import os

    from trex_gui import cli

    monkeypatch.setenv("TREX_GUI_PROFILE_DIRS", os.pathsep.join([str(tmp_path), "/x/y"]))
    monkeypatch.delenv("TREX_CLIENT_PATH", raising=False)
    s = cli.build_settings(cli.parse_args([]))
    assert [str(src[1]) for src in s.profile_sources] == [str(tmp_path), str(Path("/x/y"))]


@pytest.mark.parametrize("bad", ["", "   "])
def test_empty_env_profile_dirs(monkeypatch, bad):
    from trex_gui import cli

    monkeypatch.setenv("TREX_GUI_PROFILE_DIRS", bad)
    assert cli.parse_args([]).profile_dir == []


ASTF_LIKE = """from trex.astf.api import *
class Prof1():
    def get_profile(self, tunables, **kwargs):
        return ASTFProfile(cap_list=[ASTFCapInfo(file="../avl/x.pcap")])
def register():
    return Prof1()
"""


def test_profiles_carry_their_mode(tmp_path: Path):
    """#8: TRex's astf/ folder lists only Python profiles as ASTF; custom folders are detected."""
    from trex_gui.profiles import ProfileLibrary

    astf_dir, custom = tmp_path / "astf", tmp_path / "custom"
    astf_dir.mkdir()
    custom.mkdir()
    (astf_dir / "http_simple.py").write_text(ASTF_LIKE, encoding="utf-8")
    (astf_dir / "cc_http.yaml").write_text("# client config\n", encoding="utf-8")
    (astf_dir / "nginx.pcap").write_bytes(b"pcap")
    (custom / "mine_astf.py").write_text(ASTF_LIKE, encoding="utf-8")
    (custom / "bench.py").write_text(BENCH_LIKE, encoding="utf-8")
    (custom / "replay.pcap").write_bytes(b"pcap")
    lib = ProfileLibrary([("TRex ASTF examples", astf_dir, "ASTF"), ("Custom", custom, None)])
    got = {p.name: p.mode for p in lib.scan().profiles}
    assert got == {
        "http_simple.py": "ASTF",
        "mine_astf.py": "ASTF",
        "bench.py": "STL",
        "replay.pcap": "STL",
    }
