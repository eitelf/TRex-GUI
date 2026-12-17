"""Start/stop TRex through TRex's official daemon (#30, D-027).

``trex_daemon_server`` ships with every TRex release and runs on the TRex host (JSON-RPC,
port 8090). It starts ``t-rex-64 -i`` in STL or ASTF mode, stops it and reports its state,
so a saved server can be managed while TRex itself is down. We use the release's own client
(``trex_stf_lib.trex_client.CTRexClient``); no SSH, no CLI (D-001).

The daemon also lists the host's NICs, reads the host's platform config and stores pushed
files. The GUI uses this to make and use a TRex config on a host without one (#41, D-038).
"""

from __future__ import annotations

import re
import tempfile
import time
from pathlib import Path
from typing import Any, Literal, Protocol

from pydantic import BaseModel, Field, field_validator

from ..hostnet import HOSTNET_FILE, HostNetwork, parse, unavailable
from .errors import TrexGuiError
from .trex_config import (
    HostTrexConfig,
    InvalidTrexConfigError,
    NicInfo,
    TrexConfig,
    TrexConfigMissingError,
    nics_from_devices,
    parse_yaml,
    render_yaml,
)

Mode = Literal["STL", "ASTF"]
# where the platform config comes from: made in the GUI, the host's own file, or none at all
ConfigSource = Literal["gui", "host", "missing"]
DEFAULT_CFG = "/etc/trex_cfg.yaml"
PUSHED_CFG = "trex_gui_cfg.yaml"  # name in the daemon's files directory (/tmp/trex_files)
# the daemon's words when the config file is not there (trex_server.py, _check_zmq_port)
_CFG_MISSING = re.compile(r'Platform config file "([^"]*)" does not exist')

# what may go into the TRex command line that the daemon (root on the TRex host) builds:
# no quotes, no shell or glob characters, no "..". The daemon splits with shlex, no shell.
_SAFE_ARGS = re.compile(r"^[A-Za-z0-9_=.,:/@+ -]*$")


class DaemonError(TrexGuiError):
    """The daemon answered with an error (e.g. TRex failed to start)."""

    code = "daemon_error"


class DaemonUnreachableError(TrexGuiError):
    code = "daemon_unreachable"


class DaemonSettings(BaseModel):
    """How the GUI starts TRex on this server through its daemon."""

    port: int = Field(8090, ge=1, le=65535, description="trex_daemon_server JSON-RPC port")
    mode: Mode = Field("ASTF", description="default mode for Start (ASTF, #34)")
    cfg: str | None = Field(
        None, max_length=255, description="TRex config file on the TRex host (--cfg)"
    )
    cores: int | None = Field(None, ge=1, le=128, description="data-plane cores (-c)")
    software: bool = Field(False, description="--software: works with any NIC")
    extra_args: str = Field("", max_length=255, description="more t-rex-64 arguments")
    trex_config: TrexConfig | None = Field(
        None,
        description="platform config made in the GUI (#41); pushed to the host before each "
        "start and used instead of cfg",
    )

    @field_validator("cfg", "extra_args")
    @classmethod
    def _safe(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = v.strip()
        if not _SAFE_ARGS.match(v) or ".." in v:
            raise ValueError("only letters, digits, spaces and _ = . , : / @ + - are allowed")
        return v

    @field_validator("cfg")
    @classmethod
    def _cfg_none_if_empty(cls, v: str | None) -> str | None:
        return v or None


class DaemonStatus(BaseModel):
    reachable: bool
    running: bool = False
    mode: Mode | None = None  # of the running TRex, from its command line
    state: str | None = None  # the daemon's words: Idle / Starting / Running
    message: str | None = None
    version: str | None = None
    command: str | None = None
    # the platform config a start uses (#41): gui / host / missing; None = not known
    config: ConfigSource | None = None
    # the config the running TRex uses (#51): gui = the pushed GUI file, host = a file of the
    # host; None = not running or not known. running_trex_config: the pushed file, read back.
    running_config: Literal["gui", "host"] | None = None
    running_trex_config: TrexConfig | None = None
    checked_at: float = Field(default_factory=time.time)


class TrexDaemon(Protocol):
    def status(self) -> DaemonStatus: ...
    def start(self, mode: Mode, timeout: float = 120) -> None: ...
    def stop(self) -> None: ...
    def log(self) -> str: ...
    def devices(self) -> list[NicInfo]: ...
    def host_config(self) -> HostTrexConfig: ...
    def host_network(self) -> HostNetwork: ...


def cfg_of(command: str | None) -> str | None:
    """The ``--cfg`` file of a TRex command line; None = TRex's default /etc/trex_cfg.yaml."""
    m = re.search(r"(?:^|\s)--cfg(?:=|\s+)(\S+)", command or "")
    return m.group(1) if m else None


def software_mode(st: DaemonStatus | None) -> bool | None:
    """#52: TRex runs with --software. None: not known (TRex not running or not started by
    the daemon)."""
    if st is None or not st.running or not st.command:
        return None
    return "--software" in st.command.split()


def config_pending(saved: TrexConfig | None, st: DaemonStatus | None) -> bool:
    """#51: TRex runs with a different config than the next start uses (a restart applies
    the saved one). Not known (file not read back) = not pending, to not ask for nothing."""
    if st is None or not st.running or st.running_config is None:
        return False
    if st.running_config == "host":
        return saved is not None
    if st.running_trex_config is None:
        return False
    return saved != st.running_trex_config


def mode_of(command: str | None) -> Mode | None:
    if not command:
        return None
    return "ASTF" if re.search(r"(^|\s)--astf(\s|$)", command) else "STL"


def start_options(settings: DaemonSettings, mode: Mode, cfg: str | None = None) -> dict[str, Any]:
    """Keyword options the daemon turns into t-rex-64 flags (``-c 1 --software --cfg ...``).
    ``cfg`` is the pushed GUI config; it wins over the entry's config file."""
    opts: dict[str, Any] = {}
    if settings.software:
        opts["software"] = True
    if settings.cores:
        opts["c"] = settings.cores
    if cfg or settings.cfg:
        opts["cfg"] = cfg or settings.cfg
    if mode == "ASTF":
        opts["astf"] = True
    return opts


class OfficialDaemon:
    """``CTRexClient`` of the TRex release (loaded from TREX_CLIENT_PATH)."""

    def __init__(
        self,
        host: str,
        settings: DaemonSettings,
        user: str,
        client_path: str | None = None,
        timeout: float = 10,
    ) -> None:
        self.host, self.settings, self.user = host, settings, user
        self._client_path, self._timeout = client_path, timeout

    def _client(self) -> Any:
        from .trex_loader import TrexClientNotFoundError, load_daemon_client

        try:
            mod = load_daemon_client(self._client_path)
        except TrexClientNotFoundError as e:
            from .errors import ClientNotFoundError

            raise ClientNotFoundError(str(e)) from e
        try:
            return mod.CTRexClient(
                self.host,
                trex_daemon_port=self.settings.port,
                trex_args=self.settings.extra_args,
                timeout=int(self._timeout),
                verbose=False,
            )
        except OSError as e:  # host name does not resolve
            raise DaemonUnreachableError(f"{self.host}: {e}") from e

    def _call(self, fn_name: str, *args: Any, **kwargs: Any) -> Any:
        return self._invoke(self._client(), fn_name, *args, **kwargs)

    def _invoke(self, c: Any, fn_name: str, /, *args: Any, **kwargs: Any) -> Any:
        """``fn_name`` is a CTRexClient method, or ``server.<rpc>`` for a daemon RPC that the
        client does not wrap (``get_devices_info``). Positional-only: TRex options include
        ``c`` (cores)."""
        target = c
        for part in fn_name.split("."):
            target = getattr(target, part)
        try:
            return target(*args, **kwargs)
        except TrexGuiError:
            raise
        except (OSError, ConnectionError) as e:
            raise DaemonUnreachableError(
                f"no TRex daemon at {self.host}:{self.settings.port} ({e})"
            ) from e
        except Exception as e:  # TRexError / jsonrpclib errors from the daemon
            raise classify_daemon_error(e, f"{self.host}:{self.settings.port}") from e

    def status(self) -> DaemonStatus:
        try:
            st = self._call("get_running_status") or {}
            cmds = self._call("get_trex_cmds") or []
        except DaemonUnreachableError as e:
            return DaemonStatus(reachable=False, message=e.message)
        except DaemonError as e:
            return DaemonStatus(reachable=True, message=e.message, config=self._config_source())
        command = " ".join(str(x) for x in cmds[0][1:]) if cmds else None
        # is_running() answers False for interactive TRex at times (v3.08); the daemon's state
        # and TRex's process are the truth
        state_name = getattr(st.get("state"), "name", None) or str(st.get("state") or "")
        running = bool(cmds) or state_name in ("Running", "Starting")
        version = None
        try:
            v = self._call("get_trex_version")
            version = (v or {}).get("Version") if isinstance(v, dict) else None
        except TrexGuiError:
            pass
        source, used = self._running_config(command) if running else (None, None)
        return DaemonStatus(
            reachable=True,
            running=running,
            mode=mode_of(command) if running else None,
            state=state_name or None,
            message=st.get("verbose"),
            version=version,
            command=command,
            config=self._config_source(),
            running_config=source,
            running_trex_config=used,
        )

    def _running_config(
        self, command: str | None
    ) -> tuple[Literal["gui", "host"] | None, TrexConfig | None]:
        """Which config the running TRex uses (#51): the GUI's pushed file (read back) or a
        file of the host."""
        if not command:
            return None, None
        path = cfg_of(command)
        if path is None or path.rsplit("/", 1)[-1] != PUSHED_CFG:
            return "host", None
        try:
            text = self._call("get_file", path)
            if isinstance(text, bytes):
                text = text.decode(errors="replace")
            return "gui", parse_yaml(str(text or ""))
        except TrexGuiError:  # not readable, or not a valid config any more
            return "gui", None

    def _config_source(self) -> ConfigSource | None:
        """gui: the entry has a config (pushed at start). host/missing: the host's file. The
        daemon reads its last used file (default /etc/trex_cfg.yaml); a custom ``cfg`` is
        checked only where the daemon may read it (TRex folder, files folder)."""
        if self.settings.trex_config is not None:
            return "gui"
        try:
            if self.settings.cfg and self.settings.cfg != DEFAULT_CFG:
                self._call("get_file", self.settings.cfg)
            else:
                self._call("get_trex_config")
            return "host"
        except DaemonUnreachableError:
            return None
        except DaemonError as e:
            text = e.message.lower()
            if "no such file" in text or "does not exist" in text:
                return "missing"
            return None  # e.g. a path the daemon may not read: not known

    def push_config(self, c: Any) -> str:
        """Write the GUI config into the daemon's files folder; returns its path there."""
        cfg = self.settings.trex_config
        assert cfg is not None
        folder = str(self._invoke(c, "get_trex_files_path") or "/tmp/trex_files").rstrip("/")
        path = f"{folder}/{PUSHED_CFG}"
        DaemonSettings(cfg=path)  # the same check as a typed path (it goes on the command line)
        with tempfile.TemporaryDirectory(prefix="trex-gui-") as tmp:
            local = Path(tmp) / PUSHED_CFG
            local.write_text(render_yaml(cfg, f"for {self.host}"), encoding="utf-8")
            if not self._invoke(c, "push_files", str(local)):
                raise DaemonError(f"the TRex daemon could not store {path}")
        return path

    def start(self, mode: Mode, timeout: float = 120) -> None:
        if self.status().running:
            raise DaemonError("TRex is already running; stop it first")
        c = self._client()
        pushed = self.push_config(c) if self.settings.trex_config is not None else None
        try:
            self._invoke(
                c,
                "start_stateless",
                block_to_success=True,
                timeout=int(timeout),
                user=self.user,
                **start_options(self.settings, mode, pushed),
            )
        except DaemonError as e:
            missing = _CFG_MISSING.search(e.message)
            if missing:
                raise TrexConfigMissingError(
                    f"no TRex config on {self.host} ({missing.group(1)} does not exist); "
                    "make one with the guided setup"
                ) from e
            raise

    def stop(self, wait: float = 10) -> None:
        """Stop TRex, then wait until the daemon no longer lists it: the TRex process can show
        in ``get_trex_cmds`` (``ps``) for a moment after ``force_kill`` returns."""
        self._call("force_kill", confirm=False)
        deadline = time.monotonic() + wait
        while self.status().running and time.monotonic() < deadline:
            time.sleep(0.5)

    def log(self) -> str:
        return str(self._call("get_trex_log") or "")

    def devices(self) -> list[NicInfo]:
        return nics_from_devices(self._call("server.get_devices_info"))

    def host_config(self) -> HostTrexConfig:
        try:
            if self.settings.cfg and self.settings.cfg != DEFAULT_CFG:
                text = self._call("get_file", self.settings.cfg)
                if isinstance(text, bytes):
                    text = text.decode(errors="replace")
            else:
                text = self._call("get_trex_config")
        except DaemonError as e:
            return HostTrexConfig(present=False, error=e.message)
        text = str(text or "")
        try:
            return HostTrexConfig(present=True, yaml=text, config=parse_yaml(text))
        except InvalidTrexConfigError as e:
            return HostTrexConfig(present=True, yaml=text, error=e.message)

    def host_network(self) -> HostNetwork:
        """IP addresses and DHCP leases of the host (#50), as the helper on the host wrote
        them into the daemon's files folder. No helper: ``available=False`` and why."""
        c = self._client()
        folder = str(self._invoke(c, "get_trex_files_path") or "/tmp/trex_files").rstrip("/")
        try:
            data = self._invoke(c, "get_file", f"{folder}/{HOSTNET_FILE}")
        except DaemonError as e:
            return unavailable(
                f"no host network data on the host ({e.message}). Install the helper "
                "trex-host-netinfo on the TRex host (wiki: Install TRex, step 7)."
            )
        return parse(data if isinstance(data, bytes | str) else str(data or ""))


def _daemon_message(e: Exception) -> str:
    """TRexError carries (code, message) or a plain text; keep it short and readable."""
    args = getattr(e, "args", ())
    text = str(args[-1]) if args else str(e)
    return text.strip().splitlines()[0][:400] if text.strip() else type(e).__name__


def _fault(e: Exception) -> tuple[int, str] | None:
    """A JSON-RPC fault from the daemon: jsonrpclib raises ``ProtocolError((code, message))``,
    TRex's own errors carry ``(code, message, ...)``. A transport error carries no int code."""
    args = getattr(e, "args", ())
    inner = args[0] if len(args) == 1 and isinstance(args[0], tuple) else args
    if len(inner) >= 2 and isinstance(inner[0], int) and isinstance(inner[1], str):
        return inner[0], inner[1]
    return None


def fault_message(text: str) -> str:
    """The reason in a daemon fault. A server exception arrives as
    ``Server error: File "...", line N, in f | Exception: <reason>``."""
    text = text.strip()
    if " | " in text:
        text = text.rsplit(" | ", 1)[1]
    text = re.sub(r"^\w*(Exception|Error):\s*", "", text)
    text = text.strip().splitlines()[0] if text.strip() else ""
    return text[:400]


def classify_daemon_error(e: Exception, where: str) -> TrexGuiError:
    """The daemon answered with an error -> DaemonError; no answer at all -> unreachable (#40)."""
    fault = _fault(e)
    if fault is not None:
        return DaemonError(fault_message(fault[1]) or _daemon_message(e))
    name = type(e).__name__
    if "Protocol" in name or "Transport" in name:
        return DaemonUnreachableError(f"no TRex daemon at {where} ({e})")
    return DaemonError(_daemon_message(e))
