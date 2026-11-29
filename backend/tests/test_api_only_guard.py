"""Architecture guards for DECISIONS.md D-001 (API-only) and D-002 (layering).

These fail the build if production code:
- calls TRex console parsers (``*_line`` methods), which take CLI strings instead of using the API
- spawns processes (subprocess / os.system / os.popen) to drive TRex
- imports the TRex client (``trex`` package) anywhere outside the adapter layer
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src" / "trex_gui"
ADAPTER_DIR = SRC / "adapter"
FORBIDDEN_MODULES = {"subprocess", "pty", "pexpect"}
FORBIDDEN_OS_CALLS = {"system", "popen", "spawnl", "spawnv", "execv", "execl"}

SOURCES = sorted(SRC.rglob("*.py"))


def _rel(path: Path) -> str:
    return path.relative_to(SRC).as_posix()


def test_sources_found():
    assert SOURCES, f"no sources under {SRC}"


@pytest.mark.parametrize("path", SOURCES, ids=_rel)
def test_no_console_line_methods(path: Path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    bad = [
        f"line {n.lineno}: .{n.attr}"
        for n in ast.walk(tree)
        if isinstance(n, ast.Attribute) and n.attr.endswith("_line")
    ]
    assert not bad, f"console *_line methods are forbidden (D-001): {bad}"


@pytest.mark.parametrize("path", SOURCES, ids=_rel)
def test_no_process_spawning(path: Path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    bad = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            bad += [a.name for a in n.names if a.name.split(".")[0] in FORBIDDEN_MODULES]
        elif isinstance(n, ast.ImportFrom) and n.module:
            if n.module.split(".")[0] in FORBIDDEN_MODULES:
                bad.append(n.module)
        elif (
            isinstance(n, ast.Attribute)
            and isinstance(n.value, ast.Name)
            and n.value.id == "os"
            and n.attr in FORBIDDEN_OS_CALLS
        ):
            bad.append(f"os.{n.attr}")
    assert not bad, f"process spawning is forbidden (D-001): {bad}"


@pytest.mark.parametrize("path", SOURCES, ids=_rel)
def test_trex_client_only_imported_in_adapter(path: Path):
    if ADAPTER_DIR in path.parents:
        return
    tree = ast.parse(path.read_text(encoding="utf-8"))
    bad = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            bad += [a.name for a in n.names if a.name.split(".")[0] == "trex"]
        elif isinstance(n, ast.ImportFrom) and n.module and n.module.split(".")[0] == "trex":
            bad.append(n.module)
    assert not bad, f"only the adapter layer may import the TRex client (D-002): {bad}"
