"""Locate and import the official TRex Python client, cross-platform (DECISIONS.md D-005, D-010).

The TRex release ships its client under ``automation/trex_control_plane/interactive`` together
with vendored dependencies in ``external_libs``. Two of them only work on Linux:

* ``pyzmq-ctypes`` loads a bundled Linux ``libzmq.so``.
* ``scapy-2.4.3`` fails to import on Windows.

So after TRex's own loader runs, we swap those two for the pip packages ``pyzmq`` and
``scapy``, which have wheels for Linux, macOS and Windows. We also stop scapy from consulting
the GUI host's routing table and interfaces when it fills default MAC addresses. TRex overrides
the source MAC with the port's MAC anyway, and the GUI host's NICs are irrelevant to the server.

No TRex source file is modified.
"""

from __future__ import annotations

import importlib
import importlib.util
import logging
import os
import sys
import threading
from pathlib import Path
from types import ModuleType

ENV_CLIENT_PATH = "TREX_CLIENT_PATH"
# vendored external_libs directory prefix -> top-level module provided by a pip package instead
PIP_OVERRIDES = {"pyzmq-ctypes": "zmq", "scapy-": "scapy"}

_lock = threading.Lock()
_stl_api: ModuleType | None = None


class TrexClientNotFoundError(RuntimeError):
    pass


def resolve_client_dirs(client_path: str | os.PathLike[str] | None = None) -> tuple[Path, Path]:
    """Return ``(interactive_dir, external_libs_dir)``.

    ``client_path`` (or ``$TREX_CLIENT_PATH``) may be the TRex release root (e.g. ``v3.08``),
    its ``automation/trex_control_plane/interactive`` directory, or a directory that contains
    both ``interactive`` and ``external_libs``.
    """
    raw = client_path or os.environ.get(ENV_CLIENT_PATH)
    if not raw:
        raise TrexClientNotFoundError(
            f"TRex client not configured: set {ENV_CLIENT_PATH} to your TRex release directory"
        )
    root = Path(raw).expanduser().resolve()
    candidates = [
        (root / "automation" / "trex_control_plane" / "interactive", root / "external_libs"),
        (root / "interactive", root / "external_libs"),
        (root, root.parents[2] / "external_libs" if len(root.parents) > 2 else root),
        (root, root.parent / "external_libs"),
    ]
    for interactive, ext in candidates:
        if (interactive / "trex" / "stl" / "api.py").is_file() and ext.is_dir():
            return interactive, ext
    raise TrexClientNotFoundError(f"no TRex client (trex/stl/api.py + external_libs) under {root}")


def _purge_modules(top_level: str) -> None:
    for name in [m for m in sys.modules if m == top_level or m.startswith(top_level + ".")]:
        del sys.modules[name]


def _make_scapy_headless() -> None:
    import scapy.layers.inet6  # noqa: F401  (registers conf.route6)
    import scapy.route  # noqa: F401  (registers conf.route)
    from scapy.config import conf

    conf.route.route = lambda *a, **k: (None, "0.0.0.0", "0.0.0.0")
    if getattr(conf, "route6", None) is not None:
        conf.route6.route = lambda *a, **k: (None, "::", "::")
    logging.getLogger("scapy.runtime").setLevel(logging.ERROR)
    logging.getLogger("scapy").setLevel(logging.ERROR)


def load_stl_api(client_path: str | os.PathLike[str] | None = None) -> ModuleType:
    """Import and return ``trex.stl.api``. Idempotent and thread-safe."""
    global _stl_api
    with _lock:
        if _stl_api is not None:
            return _stl_api
        interactive, ext = resolve_client_dirs(client_path)
        for module in PIP_OVERRIDES.values():
            # find_spec does not import: importing then purging a C-extension package such as
            # pyzmq leaves two copies of its exception classes (zmq.Again would no longer match).
            if importlib.util.find_spec(module) is None:
                raise TrexClientNotFoundError(
                    f"python package for {module!r} missing: pip install 'trex-gui[trex]'"
                )

        # TRex's loader evicts already-imported modules that share a name with its vendored
        # libs. Keep the pip copies alive and put them back afterwards.
        saved = {
            name: mod
            for name, mod in sys.modules.items()
            if name.split(".")[0] in PIP_OVERRIDES.values()
        }

        os.environ["TREX_EXT_LIBS"] = str(ext)
        if str(interactive) not in sys.path:
            sys.path.insert(0, str(interactive))
        importlib.import_module("trex")  # runs TRex's external_libs loader

        sys.path[:] = [
            p for p in sys.path if not any(Path(p).name.startswith(v) for v in PIP_OVERRIDES)
        ]
        for module in PIP_OVERRIDES.values():
            _purge_modules(module)
        sys.modules.update(saved)
        _make_scapy_headless()

        _stl_api = importlib.import_module("trex.stl.api")
        return _stl_api
