"""Locate and import the official TRex Python client, cross-platform (DECISIONS.md D-005, D-017).

The TRex release ships its client under ``automation/trex_control_plane/interactive`` together
with vendored dependencies in ``external_libs``. Two of them need help outside Linux:

* ``pyzmq-ctypes`` loads a bundled Linux ``libzmq.so``, so it is swapped for the pip ``pyzmq``
  package (wheels for every OS).
* ``scapy-2.4.3`` is a **Cisco-patched fork** (e.g. ``Packet._offset``/``dump_offsets`` used by
  TRex's field engine and ``RawPcapReader.read_all`` used by pcap profiles), so it must stay:
  upstream scapy breaks about half of the TRex example profiles (verified 2026-11-29, D-017).
  The fork stripped scapy's Windows support (``scapy.arch`` exports nothing there), so on
  non-Linux hosts the missing OS functions are filled with inert "no local interfaces" stubs.
  TRex only uses scapy to *build* packets in the client; sending and sniffing happen on the
  TRex server.

We also stop scapy from consulting the GUI host's routing table and interfaces when it fills
default MAC/IP fields: TRex fills the source MAC from the port configuration, and the GUI
host's NICs are irrelevant to the server.

No TRex source file is modified.
"""

from __future__ import annotations

import importlib
import importlib.util
import logging
import os
import sys
import threading
import time
from pathlib import Path
from types import ModuleType

ENV_CLIENT_PATH = "TREX_CLIENT_PATH"
# vendored external_libs directory prefix -> top-level module provided by a pip package instead
PIP_OVERRIDES = {"pyzmq-ctypes": "zmq"}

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


def _shim_removed_stdlib() -> list[str]:
    """Python 3.13 removed ``cgi``; TRex's scapy fork still imports it (scapy/themes.py, only
    for ``cgi.escape`` in an IPython prompt). Provide a minimal stand-in when it is missing."""
    added = []
    if "cgi" not in sys.modules and importlib.util.find_spec("cgi") is None:
        import html
        import types

        cgi = types.ModuleType("cgi", "trex-gui shim for TRex's scapy fork (removed in 3.13)")
        cgi.escape = lambda s, quote=False: html.escape(s, quote=quote)  # type: ignore[attr-defined]
        sys.modules["cgi"] = cgi
        added.append("cgi")
    return added


def _fill_scapy_arch() -> list[str]:
    """Give TRex's scapy fork the OS functions it lacks outside Linux (see module docstring).
    Must run before any other scapy module does ``from scapy.arch import ...``."""
    import scapy.arch as arch
    import scapy.consts as consts
    from scapy.data import ARPHDR_ETHER

    if consts.LINUX:
        return []
    loopback = getattr(consts, "LOOPBACK_INTERFACE", "lo")
    stubs = {
        "get_working_if": lambda: loopback,
        "get_if_list": lambda: [],
        "read_routes": lambda: [],
        "read_routes6": lambda: [],
        "in6_getifaddr": lambda: [],
        "get_if_raw_hwaddr": lambda iff: (ARPHDR_ETHER, b"\x00" * 6),
        "get_if_raw_addr": lambda iff: b"\x00" * 4,
        "get_last_packet_timestamp": lambda sock: time.time(),
        "SIOCGIFHWADDR": 0x8927,
    }
    added = []
    for name, value in stubs.items():
        if not hasattr(arch, name):
            setattr(arch, name, value)
            added.append(name)
    return added


def _make_scapy_headless() -> None:
    import scapy.route
    import scapy.route6

    # class level: covers conf.route/conf.route6 whenever (and however often) scapy creates them
    scapy.route.Route.route = lambda self, *a, **k: (None, "0.0.0.0", "0.0.0.0")
    scapy.route6.Route6.route = lambda self, *a, **k: (None, "::", "::")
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
        # TRex's scapy fork, not a pip scapy that may also be installed (D-017)
        vendored = next((Path(p) for p in sys.path if Path(p).name.startswith("scapy-")), None)
        _purge_modules("scapy")
        _shim_removed_stdlib()
        scapy = importlib.import_module("scapy")
        if vendored and vendored not in Path(scapy.__file__).resolve().parents:
            raise TrexClientNotFoundError(
                f"expected TRex's scapy from {vendored}, got {scapy.__file__}"
            )
        _fill_scapy_arch()
        _make_scapy_headless()

        _stl_api = importlib.import_module("trex.stl.api")
        return _stl_api


def load_astf_api(client_path: str | os.PathLike[str] | None = None) -> ModuleType:
    """Import and return ``trex.astf.api`` (#8), after the same setup as the STL API."""
    load_stl_api(client_path)
    return importlib.import_module("trex.astf.api")


def load_daemon_client(client_path: str | os.PathLike[str] | None = None) -> ModuleType:
    """Import ``trex_stf_lib.trex_client`` (``CTRexClient`` for trex_daemon_server, #30).

    Release layout: ``automation/trex_control_plane/stf``; exported client: ``<dir>/stf``. Both
    sit next to ``interactive``. The STL API is loaded first so TRex's module setup has run.
    """
    load_stl_api(client_path)
    interactive, _ = resolve_client_dirs(client_path)
    stf = interactive.parent / "stf"
    if not (stf / "trex_stf_lib" / "trex_client.py").is_file():
        raise TrexClientNotFoundError(
            f"no TRex daemon client (stf/trex_stf_lib) next to {interactive}; "
            "re-export or re-fetch the TRex client"
        )
    with _lock:
        if str(stf) not in sys.path:
            sys.path.append(str(stf))
        return importlib.import_module("trex_stf_lib.trex_client")


def trex_examples_dir(
    client_path: str | os.PathLike[str] | None = None, kind: str = "stl"
) -> Path | None:
    """The ``stl/`` (or ``astf/``) example profiles of the TRex release that provides the
    client, if present.

    Release layout: ``<release>/automation/trex_control_plane/interactive`` + ``<release>/stl``.
    Exported-client layout (scripts/trex_test_server.py): ``<dir>/interactive`` + ``<dir>/stl``.
    """
    try:
        interactive, _ = resolve_client_dirs(client_path)
    except TrexClientNotFoundError:
        return None
    for cand in (interactive.parents[2] / kind, interactive.parent / kind):
        if cand.is_dir():
            return cand
    return None
