"""Start/stop TRex through TRex's official daemon (#30, D-027).

``trex_daemon_server`` ships with every TRex release and runs on the TRex host (JSON-RPC,
port 8090). It starts ``t-rex-64 -i`` in STL or ASTF mode, stops it and reports its state,
so a saved server can be managed while TRex itself is down. We use the release's own client
(``trex_stf_lib.trex_client.CTRexClient``); no SSH, no CLI (D-001).
"""

from __future__ import annotations

import re
import time
from typing import Any, Literal, Protocol

from pydantic import BaseModel, Field, field_validator

from .errors import TrexGuiError

Mode = Literal["STL", "ASTF"]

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
    checked_at: float = Field(default_factory=time.time)


class TrexDaemon(Protocol):
    def status(self) -> DaemonStatus: ...
    def start(self, mode: Mode, timeout: float = 120) -> None: ...
    def stop(self) -> None: ...
    def log(self) -> str: ...


def mode_of(command: str | None) -> Mode | None:
    if not command:
        return None
    return "ASTF" if re.search(r"(^|\s)--astf(\s|$)", command) else "STL"


def start_options(settings: DaemonSettings, mode: Mode) -> dict[str, Any]:
    """Keyword options the daemon turns into t-rex-64 flags (``-c 1 --software --cfg ...``)."""
    opts: dict[str, Any] = {}
    if settings.software:
        opts["software"] = True
    if settings.cores:
        opts["c"] = settings.cores
    if settings.cfg:
        opts["cfg"] = settings.cfg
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
        c = self._client()
        try:
            return getattr(c, fn_name)(*args, **kwargs)
        except TrexGuiError:
            raise
        except (OSError, ConnectionError) as e:
            raise DaemonUnreachableError(
                f"no TRex daemon at {self.host}:{self.settings.port} ({e})"
            ) from e
        except Exception as e:  # TRexError / jsonrpclib errors from the daemon
            name = type(e).__name__
            if "Protocol" in name or "Transport" in name:
                raise DaemonUnreachableError(
                    f"no TRex daemon at {self.host}:{self.settings.port} ({e})"
                ) from e
            raise DaemonError(_daemon_message(e)) from e

    def status(self) -> DaemonStatus:
        try:
            st = self._call("get_running_status") or {}
            cmds = self._call("get_trex_cmds") or []
        except DaemonUnreachableError as e:
            return DaemonStatus(reachable=False, message=e.message)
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
        return DaemonStatus(
            reachable=True,
            running=running,
            mode=mode_of(command) if running else None,
            state=state_name or None,
            message=st.get("verbose"),
            version=version,
            command=command,
        )

    def start(self, mode: Mode, timeout: float = 120) -> None:
        if self.status().running:
            raise DaemonError("TRex is already running; stop it first")
        self._call(
            "start_stateless",
            block_to_success=True,
            timeout=int(timeout),
            user=self.user,
            **start_options(self.settings, mode),
        )

    def stop(self) -> None:
        self._call("force_kill", confirm=False)

    def log(self) -> str:
        return str(self._call("get_trex_log") or "")


def _daemon_message(e: Exception) -> str:
    """TRexError carries (code, message) or a plain text; keep it short and readable."""
    args = getattr(e, "args", ())
    text = str(args[-1]) if args else str(e)
    return text.strip().splitlines()[0][:400] if text.strip() else type(e).__name__
