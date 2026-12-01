"""Profile library (#15): TRex's bundled example profiles plus custom folders.

Profiles are listed **statically**: Python profiles are parsed with ``ast`` and never imported
or executed just to be listed (they are code, D-011). Only loading a profile onto ports runs
it, via the official client (``STLClient.add_profile``).
"""

from __future__ import annotations

import ast
import os
import re
import threading
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, Field

PROFILE_SUFFIXES = (".py", ".yaml", ".yml", ".pcap", ".cap")
MAX_FILES_PER_SOURCE = 2000
SKIP_DIRS = {"__pycache__", ".git", ".svn", "node_modules"}


class Tunable(BaseModel):
    name: str
    default: str | None = None  # repr-free text of the literal default, if any
    type: str | None = None
    choices: list[str] | None = None
    required: bool = False
    help: str | None = None


class ProfileInfo(BaseModel):
    path: str  # absolute path on the bridge host (what load_profile expects)
    name: str  # path relative to its source root, "/"-separated
    folder: str  # relative folder ("" for the root)
    source: str  # source label, e.g. "TRex examples"
    kind: str  # py | yaml | pcap
    mode: str | None = None  # "STL" | "ASTF" (#8); None = could not tell
    description: str | None = None
    tunables: list[Tunable] = Field(default_factory=list)


class ProfileSource(BaseModel):
    label: str
    path: str
    count: int = 0
    error: str | None = None


class ProfileCatalog(BaseModel):
    sources: list[ProfileSource]
    profiles: list[ProfileInfo]


# --- static analysis of Python profiles --------------------------------------------------
def profile_mode(source: str) -> str | None:
    """STL or ASTF by what the profile uses (#8): ASTF profiles build ASTFProfile objects."""
    if "trex.astf" in source or re.search(r"\bASTF[A-Z]\w*\(", source):
        return "ASTF"
    if re.search(r"trex\.stl|trex_stl_lib|\bSTL[A-Z]\w*\(", source):
        return "STL"
    return None


def _literal_text(node: ast.AST | None) -> str | None:
    if node is None:
        return None
    try:
        value = ast.literal_eval(node)
    except (ValueError, SyntaxError, TypeError):
        return ast.unparse(node)
    if value is None:
        return None
    return value if isinstance(value, str) else repr(value)


def _first_paragraph(text: str | None, limit: int = 300) -> str | None:
    if not text:
        return None
    para = text.strip().split("\n\n")[0]
    para = " ".join(line.strip() for line in para.splitlines()).strip()
    return (para[: limit - 1] + "…") if len(para) > limit else (para or None)


def _comment_description(source: str) -> str | None:
    lines = []
    for raw in source.splitlines()[:15]:
        s = raw.strip()
        if s.startswith("#!") or s.startswith("# -*-"):
            continue
        if s.startswith("#"):
            lines.append(s.lstrip("#").strip())
        elif s and lines or s:
            break
    return _first_paragraph("\n".join(lines))


def analyze_python(source: str) -> tuple[bool, str | None, list[Tunable]]:
    """Return (is_profile, description, tunables). A TRex Python profile defines register()."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return False, None, []
    is_profile = any(isinstance(n, ast.FunctionDef) and n.name == "register" for n in tree.body)
    description = _first_paragraph(ast.get_docstring(tree))
    if not description:
        for n in tree.body:
            if isinstance(n, ast.ClassDef) and (doc := ast.get_docstring(n)):
                description = _first_paragraph(doc)
                break
    description = description or _comment_description(source)

    tunables: dict[str, Tunable] = {}
    for n in ast.walk(tree):
        if not (
            isinstance(n, ast.Call)
            and isinstance(n.func, ast.Attribute)
            and n.func.attr == "add_argument"
        ):
            continue
        flags = [
            a.value
            for a in n.args
            if isinstance(a, ast.Constant) and isinstance(a.value, str) and a.value.startswith("--")
        ]
        if not flags:
            continue
        name = flags[0][2:]
        kw = {k.arg: k.value for k in n.keywords if k.arg}
        choices = None
        if "choices" in kw:
            try:
                choices = [str(c) for c in ast.literal_eval(kw["choices"])]
            except (ValueError, SyntaxError, TypeError):
                choices = None
        type_node = kw.get("type")
        type_name = (
            type_node.id
            if isinstance(type_node, ast.Name)
            else ast.unparse(type_node)
            if type_node is not None
            else None
        )
        required = False
        if "required" in kw:
            try:
                required = bool(ast.literal_eval(kw["required"]))
            except (ValueError, SyntaxError):
                required = False
        tunables.setdefault(
            name,
            Tunable(
                name=name,
                default=_literal_text(kw.get("default")),
                type=type_name,
                choices=choices,
                required=required,
                help=_first_paragraph(_literal_text(kw.get("help")), 200),
            ),
        )
    return is_profile, description, list(tunables.values())


# --- catalog ------------------------------------------------------------------------------
@dataclass
class _Cached:
    mtime_ns: int
    size: int
    info: ProfileInfo | None


class ProfileLibrary:
    """Scans the configured folders; results are cached per file (mtime + size)."""

    def __init__(
        self, sources: list[tuple[str, Path]] | list[tuple[str, Path, str | None]]
    ) -> None:
        # (label, folder[, mode]): mode = "STL"/"ASTF" for TRex's example folders, else detected
        self.sources = [(s[0], s[1], s[2] if len(s) > 2 else None) for s in sources]
        self._cache: dict[Path, _Cached] = {}
        self._lock = threading.Lock()

    def _analyze(
        self, label: str, root: Path, path: Path, source_mode: str | None = None
    ) -> ProfileInfo | None:
        rel = path.relative_to(root).as_posix()
        kind = path.suffix.lower().lstrip(".")
        kind = {"yml": "yaml", "cap": "pcap"}.get(kind, kind)
        if source_mode == "ASTF" and kind != "py":
            return None  # ASTF folder: pcaps and client configs are data, not profiles
        description, tunables = None, []
        mode = source_mode if kind == "py" else "STL"  # only STL plays yaml/pcap profiles
        if kind == "py":
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                return None
            is_profile, description, tunables = analyze_python(text)
            if not is_profile:
                return None  # helper module, not a profile
            mode = mode or profile_mode(text)
        elif kind == "yaml":
            try:
                description = _comment_description(
                    path.read_text(encoding="utf-8", errors="replace")
                )
            except OSError:
                description = None
        elif kind == "pcap":
            description = "Packet capture, replayed as a profile"
        folder = rel.rsplit("/", 1)[0] if "/" in rel else ""
        return ProfileInfo(
            path=str(path),
            name=rel,
            folder=folder,
            source=label,
            kind=kind,
            mode=mode,
            description=description,
            tunables=tunables,
        )

    def scan(self) -> ProfileCatalog:
        sources: list[ProfileSource] = []
        profiles: list[ProfileInfo] = []
        with self._lock:
            for label, root, source_mode in self.sources:
                src = ProfileSource(label=label, path=str(root))
                sources.append(src)
                if not root.is_dir():
                    src.error = "folder not found"
                    continue
                found = 0
                for dirpath, dirnames, filenames in os.walk(root):
                    dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
                    for fn in sorted(filenames):
                        if not fn.lower().endswith(PROFILE_SUFFIXES):
                            continue
                        path = Path(dirpath) / fn
                        try:
                            st = path.stat()
                        except OSError:
                            continue
                        cached = self._cache.get(path)
                        if not cached or (cached.mtime_ns, cached.size) != (
                            st.st_mtime_ns,
                            st.st_size,
                        ):
                            cached = _Cached(
                                st.st_mtime_ns,
                                st.st_size,
                                self._analyze(label, root, path, source_mode),
                            )
                            self._cache[path] = cached
                        if cached.info:
                            profiles.append(cached.info)
                            found += 1
                        if found >= MAX_FILES_PER_SOURCE:
                            src.error = f"stopped after {MAX_FILES_PER_SOURCE} profiles"
                            break
                    if found >= MAX_FILES_PER_SOURCE:
                        break
                src.count = found
        return ProfileCatalog(sources=sources, profiles=profiles)


def default_sources(
    client_path: str | os.PathLike[str] | None, extra_dirs: list[str] | None
) -> list[tuple[str, Path, str | None]]:
    """TRex examples (``stl/`` and ``astf/`` of the release that provides the client) +
    custom folders (mode detected per profile)."""
    from .adapter.trex_loader import trex_examples_dir

    out: list[tuple[str, Path, str | None]] = []
    examples = trex_examples_dir(client_path)
    if examples is not None:
        out.append(("TRex examples", examples, "STL"))
    astf = trex_examples_dir(client_path, kind="astf")
    if astf is not None:
        out.append(("TRex ASTF examples", astf, "ASTF"))
    for d in extra_dirs or []:
        p = Path(d).expanduser()
        out.append((f"Custom: {p}", p, None))
    return out
