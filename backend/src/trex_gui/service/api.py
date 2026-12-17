"""Local bridge API (REST + WebSocket) between the web UI and the adapters (D-002, D-012, D-019).

The UI talks only to this API, never to TRex directly. Since #18 the bridge is a central
dashboard: a server database (``/api/servers``) and any number of concurrently connected TRex
servers, each addressed as ``/api/servers/{id}/...``.
"""

from __future__ import annotations

import asyncio
import contextlib
import hmac
import ipaddress
import json
import logging
import os
import re
import time
from collections import deque
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import yaml
from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .. import __version__
from ..adapter import (
    ApiTimeoutError,
    ConnectionFailedError,
    InvalidStateError,
    TrexAdapter,
    TrexGuiError,
)
from ..adapter.daemon import (
    DaemonSettings,
    DaemonStatus,
    DaemonUnreachableError,
    TrexDaemon,
    config_pending,
    software_mode,
)
from ..adapter.errors import InvalidImportError
from ..adapter.models import (
    AstfStartRequest,
    AstfStats,
    DiscoveryIdentity,
    Event,
    EventSeverity,
    PgidStats,
    PortInfo,
    PortState,
    ProfileRequest,
    ServerInfo,
    StartRequest,
    StatsSnapshot,
)
from ..adapter.trex_config import (
    PARSE_LIMIT,
    HostTrexConfig,
    InvalidTrexConfigError,
    NicInfo,
    TrexConfigCheck,
    check,
    parse_config,
    parse_yaml,
    render_yaml,
)
from ..hostnet import (
    DhcpNtpServer,
    HostNetworkView,
    port_verdicts,
)
from ..hostnet import ntp_servers as dhcp_ntp_servers
from ..hostnet import parse as parse_host_network
from ..profiles import ProfileCatalog, ProfileLibrary
from ..reports.model import RecordingStatus, ReportInfo, Sample, Setup
from ..reports.store import ReportStore
from ..servers import (
    ImportResult,
    PortGroup,
    ServerEntry,
    ServerEntryIn,
    ServerStore,
    default_port_groups,
    parse_server_list,
)
from ..timeref import TimeRef, TimeRefSettings, TimeRefStatus
from .session import SessionManager

log = logging.getLogger("trex_gui.bridge")

# TrexGuiError.code -> HTTP status
IMPORT_LIMIT = 1024 * 1024  # a server list is a few KiB

HTTP_STATUS = {
    "not_connected": 409,
    "server_mode": 409,
    "daemon_unreachable": 502,
    "daemon_error": 502,
    "trex_config_missing": 409,
    "invalid_trex_config": 422,
    "report_not_found": 404,
    "connection_failed": 502,
    "client_not_found": 503,
    "timeout": 504,
    "api_version_mismatch": 502,
    "port_not_acquired": 409,
    "port_owned": 409,
    "invalid_profile": 422,
    "invalid_state": 409,
    "server_not_found": 404,
    "name_conflict": 409,
    "invalid_port_group": 422,
    "invalid_import": 422,
    "trex_error": 502,
}


@dataclass
class BridgeSettings:
    stats_interval: float = 1.0  # seconds between WebSocket pushes (default 1 Hz)
    token: str | None = None  # optional API token for scripted clients (D-015)
    static_dir: Path | None = None  # built UI (frontend/dist)
    event_history: int = 500
    # profile library (#15): (label, folder) pairs, e.g. TRex examples + custom folders
    profile_sources: list[tuple[str, Path] | tuple[str, Path, str | None]] = field(
        default_factory=list
    )
    # server database (#18): JSON file; None = in memory only (tests)
    servers_file: Path | None = None
    # entries created on first start when the database is empty (e.g. demo mode)
    seed_servers: list[ServerEntryIn] = field(default_factory=list)
    # LLDP/CDP (#26): how often the bridge runs discovery on servers that use it
    discovery_interval: float = 2.0
    # TRex daemon (#30): how often the state of managed servers is refreshed, and the
    # longest a start may take (incl. connecting right after)
    daemon_interval: float = 5.0
    daemon_start_timeout: float = 120.0
    # test reports (#31): folder for recordings and PDFs; None = in memory only (tests)
    reports_dir: Path | None = None
    report_settle: float = 1.1  # seconds between the two final readings of a recording
    # time reference (#39): GUI-wide NTP/PTP setting; None = in memory only (tests)
    timeref_file: Path | None = None
    timeref_interval: float = 60.0  # seconds between measurements
    # host network (#49): the GUI host's own helper data (/run/trex-host-netinfo.json);
    # None = not read (tests)
    host_netinfo_file: Path | None = None


# --- request / response bodies --------------------------------------------------------
class TimeRefInfo(BaseModel):
    """The GUI-wide time reference (#39): setting and last measurement."""

    settings: TimeRefSettings
    status: TimeRefStatus | None = None


class PortsBody(BaseModel):
    ports: list[int] = Field(min_length=1)


class AcquireBody(PortsBody):
    force: bool = False


class StopBody(PortsBody):
    force: bool = False


class ServiceModeBody(PortsBody):
    enabled: bool


class PortIpv4Body(BaseModel):
    """L3 mode of one port (#50): its own address and the next hop (gateway)."""

    port: int = Field(ge=0)
    src_ipv4: ipaddress.IPv4Address
    dst_ipv4: ipaddress.IPv4Address


class UpdateBody(PortsBody):
    mult: str
    force: bool = False


class StatsClearBody(BaseModel):
    ports: list[int] | None = None


class ServerState(ServerEntry):
    """A saved server plus its live connection state."""

    connected: bool = False
    info: ServerInfo | None = None
    # the groups in effect: the stored ones, or TRex's pairs once the port count is known
    effective_port_groups: list[PortGroup] = Field(default_factory=list)
    # last known state of TRex on the host, from its daemon (#30); None = not managed
    daemon_status: DaemonStatus | None = None
    # test recording in progress on this server (#31)
    recording: RecordingStatus | None = None
    # the running TRex uses a different config than the saved one: restart to apply (#51)
    config_pending: bool = False


class DaemonStartBody(BaseModel):
    mode: Literal["STL", "ASTF"] | None = Field(None, description="default: the entry's mode")
    connect: bool = Field(True, description="connect right after TRex is up")


class DaemonLog(BaseModel):
    log: str


class TrexConfigBody(BaseModel):
    """A TRex platform config for a server (#41); null = use the host's own file again."""

    config: dict[str, Any] | None = Field(
        description="the keys of trex_cfg.yaml (version, interfaces, port_info, ...)"
    )


class RecordingBody(BaseModel):
    title: str = Field("", max_length=120, description="what is tested, e.g. Pull cable A")
    note: str = Field("", max_length=2000, description="free text for the report")
    traffic: bool = Field(
        True,
        description="start loaded traffic that is not running now, stop traffic at the end (#33)",
    )


class PortGroupsBody(BaseModel):
    """``null`` resets the server to TRex's default pairs (0<->1, 2<->3, ...)."""

    groups: list[PortGroup] | None


class PortSettingsBody(BaseModel):
    """Only the fields given are changed; ``name: null`` or "" clears the name."""

    name: str | None = Field(None, max_length=64)
    discovery: bool | None = None


class ErrorBody(BaseModel):
    code: str
    message: str


# --- helpers --------------------------------------------------------------------------
def is_loopback(host: str) -> bool:
    if host in ("localhost", ""):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


_SERVER_PATH = re.compile(r"^/api/servers/([0-9a-f]+)(/|$)")


class Hub:
    """Fan-out of stats/ports/events/server list to connected WebSocket clients."""

    def __init__(self, history: int) -> None:
        self.listeners: list[Callable[[list[Event]], None]] = []
        self.clients: set[WebSocket] = set()
        self.events: deque[Event] = deque(maxlen=history)
        self._seq = 0

    async def record(self, events: list[Event]) -> None:
        """Number, store and push events: server async events, poller and API errors (#10).
        ``seq`` is unique per bridge process, so the UI can de-duplicate history and pushes."""
        if not events:
            return
        for ev in events:
            self._seq += 1
            ev.seq = self._seq
        self.events.extend(events)
        for listener in self.listeners:
            listener(events)
        data = [e.model_dump(mode="json") for e in events]
        await self.broadcast({"type": "events", "data": data})

    async def broadcast(self, message: dict[str, Any]) -> None:
        dead = []
        for ws in list(self.clients):
            try:
                await ws.send_json(message)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.clients.discard(ws)


def create_app(
    adapter_factory: Callable[[], TrexAdapter],
    settings: BridgeSettings | None = None,
    mode_factories: dict[str, Callable[[], TrexAdapter]] | None = None,
    daemon_factory: Callable[[str, DaemonSettings, str], TrexDaemon] | None = None,
) -> FastAPI:
    """``adapter_factory`` makes the STL adapter; ``mode_factories`` the adapters for other
    TRex modes ({"ASTF": ...}), used when a server answers that it runs that mode (#8)."""
    settings = settings or BridgeSettings()
    store = ServerStore(settings.servers_file)
    # seed entries are added when no entry of that name exists (e.g. a new demo server)
    known = {e.name.casefold(): e for e in store.list()}
    for seed in settings.seed_servers:
        old = known.get(seed.name.casefold())
        if old is None:
            store.create(seed)
        elif seed.daemon is not None and old.daemon is None:
            # an entry from before #30 learns that its TRex has a daemon (e.g. TRex-Demo)
            store.update(old.id, ServerEntryIn(**{**old.model_dump(), "daemon": seed.daemon}))
    sessions = SessionManager(adapter_factory, mode_factories)
    hub = Hub(settings.event_history)
    reports = ReportStore(settings.reports_dir)
    timeref = TimeRef(settings.timeref_file)  # (#39)
    hub.listeners.append(reports.add_events)

    def server_state(e: ServerEntry, live: dict) -> ServerState:
        info = live[e.id].server if e.id in live else None
        effective = e.port_groups
        if effective is None:
            effective = default_port_groups(info.port_count) if info else []
        return ServerState(
            **e.model_dump(),
            connected=e.id in live,
            info=info,
            effective_port_groups=effective,
            daemon_status=daemon_cache.get(e.id) if e.daemon else None,
            recording=reports.active(e.id),
            config_pending=config_pending(e.daemon.trex_config, daemon_cache.get(e.id))
            if e.daemon
            else False,
        )

    # --- TRex daemon (#30) -------------------------------------------------------------
    daemon_cache: dict[str, DaemonStatus] = {}

    def daemon_of(e: ServerEntry) -> TrexDaemon:
        if e.daemon is None:
            raise InvalidStateError(
                f"{e.name}: no TRex daemon configured; set it up in the server entry"
            )
        if daemon_factory is None:
            raise InvalidStateError("starting TRex is not available in this bridge")
        return daemon_factory(e.host, e.daemon, e.username)

    async def refresh_daemon(e: ServerEntry) -> DaemonStatus:
        st = await asyncio.to_thread(daemon_of(e).status)
        daemon_cache[e.id] = st
        return st

    async def daemon_once() -> None:
        managed = [e for e in store.list() if e.daemon is not None]
        before = {e.id: daemon_cache.get(e.id) for e in managed}
        await asyncio.gather(*(refresh_daemon(e) for e in managed), return_exceptions=True)
        changed = any(
            (before[e.id] is None) != (daemon_cache.get(e.id) is None)
            or (
                before[e.id] is not None
                and daemon_cache.get(e.id) is not None
                and before[e.id].model_dump(exclude={"checked_at"})
                != daemon_cache[e.id].model_dump(exclude={"checked_at"})
            )
            for e in managed
        )
        if changed:
            await push_servers()

    def server_states() -> list[ServerState]:
        live = sessions.connected()
        return [server_state(e, live) for e in store.list()]

    async def push_servers() -> None:
        await hub.broadcast(
            {"type": "servers", "data": [s.model_dump(mode="json") for s in server_states()]}
        )

    async def poll_server(server_id: str) -> None:
        s = sessions.get(server_id)
        try:
            stats: StatsSnapshot = await s.call(s.adapter.get_stats)
            ports: list[PortInfo] = await s.call(s.adapter.get_ports)
            pgids: PgidStats = await s.call(s.adapter.get_pgid_stats)
            events: list[Event] = await s.call(s.adapter.pop_events)
        except TrexGuiError as e:
            await hub.record([_error_event("bridge", e.message, server=server_id)])
            return
        tag = {"server": server_id}
        await hub.broadcast(
            {"type": "stats", **tag, "data": stats.model_dump(mode="json", by_alias=True)}
        )
        await hub.broadcast(
            {"type": "ports", **tag, "data": [p.model_dump(mode="json") for p in ports]}
        )
        await hub.broadcast({"type": "pgids", **tag, "data": pgids.model_dump(mode="json")})
        astf: AstfStats | None = None
        if s.adapter.mode == "ASTF":  # flow counters and latency (#8)
            try:
                astf = await s.call(s.adapter.get_astf_stats)
            except TrexGuiError as e:
                await hub.record([_error_event("bridge", e.message, server=server_id)])
            else:
                await hub.broadcast({"type": "astf", **tag, "data": astf.model_dump(mode="json")})
        for ev in events:
            ev.server = server_id
        await hub.record(events)
        if reports.active(server_id):  # one sample per second for the test report (#31)
            keep = reports.add_sample(
                server_id,
                Sample(
                    t=stats.timestamp,  # when the counters were read
                    stats=stats,
                    ports=ports,
                    pgids=pgids if (pgids.flow or pgids.latency) else None,
                    astf=astf if s.adapter.mode == "ASTF" else None,
                ),
            )
            if not keep:
                await finish_recording(
                    server_id, "the recording reached its maximum length", final_samples=False
                )

    async def poll_once() -> None:
        # servers are polled concurrently: each has its own worker thread (D-019). Without a
        # browser, only servers that are being recorded (#31).
        ids = list(sessions.connected())
        if not hub.clients:
            ids = [i for i in ids if reports.active(i)]
        results = await asyncio.gather(*(poll_server(i) for i in ids), return_exceptions=True)
        for sid, r in zip(ids, results, strict=True):
            if isinstance(r, Exception) and not isinstance(r, TrexGuiError):
                log.error("polling server %s failed: %r", sid, r)

    # --- LLDP/CDP (#26): runs whether or not a browser is open, so advertisements keep
    # flowing and neighbors don't expire. Servers without discovery ports cost nothing.
    discovery_used: set[str] = set()
    discovery_errors: dict[str, str] = {}

    def identity_of(e: ServerEntry) -> DiscoveryIdentity:
        return DiscoveryIdentity(
            system_name=e.name,
            system_description=f"TRex traffic generator {e.host} (TRex GUI {__version__})",
            port_names=e.port_names(),
        )

    async def discovery_server(server_id: str) -> None:
        if not sessions.is_connected(server_id):
            return
        e = store.get(server_id)
        s = sessions.get(server_id)
        # on the server's worker thread, like every adapter call (D-019)
        await s.call(s.adapter.set_software_mode, software_mode(daemon_cache.get(server_id)))
        wanted = e.discovery_ports()
        if not wanted and server_id not in discovery_used:
            return
        try:
            await s.call(s.adapter.sync_discovery, wanted, identity_of(e))
        except TrexGuiError as err:
            if discovery_errors.get(server_id) != err.message:  # report each problem once
                discovery_errors[server_id] = err.message
                msg = f"LLDP/CDP discovery: {err.message}"
                await hub.record([_error_event("bridge", msg, server=server_id)])
            return
        discovery_errors.pop(server_id, None)
        if wanted:
            discovery_used.add(server_id)
        else:
            discovery_used.discard(server_id)

    async def discovery_once() -> None:
        ids = list(sessions.connected())
        results = await asyncio.gather(*(discovery_server(i) for i in ids), return_exceptions=True)
        for sid, r in zip(ids, results, strict=True):
            if isinstance(r, Exception):
                log.error("LLDP/CDP discovery on server %s failed: %r", sid, r)

    async def check_timeref(server_id: str | None = None) -> TimeRefStatus | None:
        """Measure the GUI clock against the reference (#39); recordings keep the result."""
        if timeref.settings.source == "none":
            return None
        st = await asyncio.to_thread(timeref.check)
        if st is not None:
            reports.add_timeref(st, server_id)
            await hub.broadcast({"type": "timeref", "data": st.model_dump(mode="json")})
        return st

    async def poller() -> None:
        next_discovery = 0.0
        next_daemon = 0.0
        next_timeref = 0.0
        while True:
            await asyncio.sleep(settings.stats_interval)
            if time.monotonic() >= next_timeref:
                next_timeref = time.monotonic() + settings.timeref_interval
                try:
                    await check_timeref()
                except Exception:
                    log.exception("time reference check failed")
            if hub.clients and time.monotonic() >= next_daemon:
                next_daemon = time.monotonic() + settings.daemon_interval
                try:
                    await daemon_once()
                except Exception:
                    log.exception("daemon status tick failed")
            if time.monotonic() >= next_discovery:
                next_discovery = time.monotonic() + settings.discovery_interval
                try:
                    await discovery_once()
                except Exception:
                    log.exception("discovery tick failed")
            if hub.clients or reports.recording_servers():
                try:
                    await poll_once()
                except Exception:  # never let the poller die
                    log.exception("stats poller failed")

    @contextlib.asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        task = asyncio.create_task(poller())
        try:
            yield
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
            await asyncio.get_running_loop().run_in_executor(None, sessions.close_all)

    app = FastAPI(
        title="TRex GUI bridge",
        version=__version__,
        openapi_url="/api/openapi.json",
        docs_url="/api/docs",
        redoc_url=None,
        lifespan=lifespan,
    )
    app.state.sessions = sessions
    app.state.store = store
    app.state.hub = hub
    app.state.settings = settings
    app.state.poll_once = poll_once
    app.state.discovery_once = discovery_once
    app.state.reports = reports
    app.state.timeref = timeref

    def _token_ok(supplied: str | None) -> bool:
        return settings.token is None or (
            supplied is not None and hmac.compare_digest(supplied, settings.token)
        )

    @app.middleware("http")
    async def auth(request: Request, call_next):  # type: ignore[no-untyped-def]
        if settings.token and request.url.path.startswith("/api/"):
            header = request.headers.get("authorization", "")
            supplied = header[7:] if header.lower().startswith("bearer ") else None
            if not _token_ok(supplied or request.query_params.get("token")):
                return JSONResponse(
                    {"code": "unauthorized", "message": "missing or bad token"}, 401
                )
        return await call_next(request)

    @app.exception_handler(TrexGuiError)
    async def trex_error(request: Request, exc: TrexGuiError) -> JSONResponse:
        path = request.url.path
        m = _SERVER_PATH.match(path)
        action = _SERVER_PATH.sub("", path).removeprefix("/api/") or "server"
        await hub.record(
            [_error_event("api", f"{action}: {exc.message}", exc.code, server=m and m.group(1))]
        )
        return JSONResponse(
            ErrorBody(code=exc.code, message=exc.message).model_dump(),
            status_code=HTTP_STATUS.get(exc.code, 502),
        )

    errors: dict[int | str, dict[str, Any]] = {
        404: {"model": ErrorBody},
        409: {"model": ErrorBody},
        502: {"model": ErrorBody},
    }

    # --- time reference (#39) -------------------------------------------------------------
    @app.get("/api/timeref", response_model=TimeRefInfo)
    async def get_timeref() -> TimeRefInfo:
        return TimeRefInfo(settings=timeref.settings, status=timeref.status)

    @app.put("/api/timeref", response_model=TimeRefInfo)
    async def set_timeref(body: TimeRefSettings) -> TimeRefInfo:
        """Set the NTP/PTP reference for the whole GUI and measure right away."""
        timeref.save(body)
        st = await check_timeref()
        what = "off" if body.source == "none" else (st.reference or body.source) if st else ""
        await hub.record(
            [
                Event(
                    timestamp=time.time(),
                    severity=EventSeverity.INFO if st is None or st.ok else EventSeverity.WARNING,
                    source="bridge",
                    message=f"Time reference: {what}"
                    + (f" ({st.message})" if st is not None and st.message else ""),
                )
            ]
        )
        return TimeRefInfo(settings=timeref.settings, status=timeref.status)

    @app.post("/api/timeref/check", response_model=TimeRefInfo)
    async def check_timeref_now() -> TimeRefInfo:
        await check_timeref()
        return TimeRefInfo(settings=timeref.settings, status=timeref.status)

    @app.get("/api/timeref/dhcp-ntp", response_model=list[DhcpNtpServer])
    async def timeref_dhcp_ntp() -> list[DhcpNtpServer]:
        """NTP servers that DHCP gave to the GUI host (its helper file) and to the TRex hosts
        (their helper data, read through the daemon) (#49). Hosts without data are left out."""
        found: list[DhcpNtpServer] = []
        local = settings.host_netinfo_file
        if local is not None:
            try:
                text = await asyncio.to_thread(local.read_text, encoding="utf-8")
                found += dhcp_ntp_servers(parse_host_network(text), "GUI server")
            except OSError:
                pass  # no helper on the GUI host

        async def of(e: ServerEntry) -> list[DhcpNtpServer]:
            try:
                net = await asyncio.to_thread(daemon_of(e).host_network)
            except TrexGuiError:
                return []
            return dhcp_ntp_servers(net, e.name)

        for part in await asyncio.gather(*(of(e) for e in store.list() if e.daemon)):
            found += part
        return found

    @app.get("/api/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    # --- server database (#18) ---------------------------------------------------------
    @app.get("/api/servers", response_model=list[ServerState])
    async def list_servers() -> list[ServerState]:
        return server_states()

    @app.post("/api/servers", response_model=ServerState, status_code=201, responses=errors)
    async def create_server(body: ServerEntryIn) -> ServerState:
        entry = store.create(body)
        await push_servers()
        return ServerState(**entry.model_dump())

    @app.put("/api/servers/{sid}", response_model=ServerState, responses=errors)
    async def update_server(sid: str, body: ServerEntryIn) -> ServerState:
        """Changes to address/ports/user apply on the next connect."""
        entry = store.update(sid, body)
        await push_servers()
        return next(s for s in server_states() if s.id == entry.id)

    @app.delete("/api/servers/{sid}", status_code=204, responses=errors)
    async def delete_server(sid: str) -> None:
        store.get(sid)
        await sessions.disconnect(sid)
        store.delete(sid)
        await push_servers()

    # --- import / export of the server list (#35) -------------------------------------------
    @app.get(
        "/api/servers/export",
        responses={200: {"content": {"application/yaml": {}, "application/json": {}}}},
    )
    async def export_servers(format: Literal["yaml", "json"] = "yaml") -> Response:  # noqa: A002
        """The saved servers as a file another TRex GUI can import (YAML or JSON)."""
        data = store.export()
        if format == "json":
            body, media = json.dumps(data, indent=2) + "\n", "application/json"
        else:
            body = yaml.safe_dump(data, sort_keys=False, allow_unicode=True)
            media = "application/yaml"
        return Response(
            body,
            media_type=media,
            headers={"Content-Disposition": f'attachment; filename="trex-gui-servers.{format}"'},
        )

    @app.post(
        "/api/servers/import",
        response_model=ImportResult,
        responses=errors,
        openapi_extra={
            "requestBody": {
                "required": True,
                "content": {
                    "application/yaml": {"schema": {"type": "string"}},
                    "application/json": {"schema": {"type": "object"}},
                },
            }
        },
    )
    async def import_servers(request: Request) -> ImportResult:
        """Merge a YAML or JSON server list by name: existing entries are updated, new ones
        added, none deleted. Nothing changes if any entry is invalid."""
        raw = await request.body()
        if len(raw) > IMPORT_LIMIT:
            raise InvalidImportError(f"the file is larger than {IMPORT_LIMIT // 1024} KiB")
        try:
            doc = yaml.safe_load(raw.decode("utf-8-sig"))  # JSON is valid YAML too
        except (UnicodeDecodeError, yaml.YAMLError) as e:
            raise InvalidImportError(f"not valid YAML or JSON: {str(e).splitlines()[0]}") from e
        result = store.import_entries(parse_server_list(doc))
        await hub.record(
            [
                Event(
                    timestamp=time.time(),
                    severity=EventSeverity.INFO,
                    source="bridge",
                    message=f"Imported server list: {len(result.added)} added, "
                    f"{len(result.updated)} updated",
                )
            ]
        )
        await push_servers()
        return result

    @app.post("/api/servers/{sid}/connect", response_model=ServerInfo, responses=errors)
    async def connect(sid: str) -> ServerInfo:
        entry = store.get(sid)
        try:
            info = await sessions.connect(sid, entry.connection())
        finally:
            await push_servers()
        store.touch_connected(sid)
        await push_servers()
        return info

    @app.post("/api/servers/{sid}/disconnect", status_code=204, responses=errors)
    async def disconnect(sid: str) -> None:
        store.get(sid)
        if reports.active(sid):
            await finish_recording(sid, "the server was disconnected")
        await sessions.disconnect(sid)
        await push_servers()

    # --- test recordings and reports (#31) -----------------------------------------------
    def act(sid: str, text: str, **details: Any) -> None:
        reports.add_action(sid, text, **details)

    # --- traffic that follows the recording (#33) --------------------------------------
    last_mult: dict[str, dict[int, str]] = {}  # server -> port -> last STL multiplier
    last_astf: dict[str, AstfStartRequest] = {}  # server -> last ASTF start
    record_traffic: dict[str, bool] = {}  # server -> the recording starts/stops traffic

    def forget_rate(sid: str, ports: list[int] | None) -> None:
        """The remembered start rate belongs to the loaded profile: drop it with the profile."""
        if not ports:  # all ports
            last_mult.pop(sid, None)
            last_astf.pop(sid, None)
            return
        for p in ports:
            last_mult.get(sid, {}).pop(p, None)
        last_astf.pop(sid, None)

    def note(sid: str, message: str, severity: EventSeverity = EventSeverity.INFO) -> Event:
        return Event(
            timestamp=time.time(), severity=severity, source="bridge", message=message, server=sid
        )

    async def start_loaded_traffic(sid: str, s: Any, ports: list[PortInfo]) -> None:
        """Start what is loaded but not running, on ports this GUI owns: STL with each
        port's last multiplier (else the profile's own rate, "1"), ASTF with its last start
        options. Continuous: the recording's stop ends it."""
        loaded = [p for p in ports if p.state == PortState.STREAMS and p.acquired]
        events: list[Event] = []
        try:
            if s.adapter.mode == "ASTF":
                if loaded and len(loaded) == len(ports):
                    last = last_astf.get(sid) or AstfStartRequest()
                    req = last.model_copy(update={"duration": -1})
                    await s.call(s.adapter.start_astf, req)
                    act(
                        sid,
                        "Started ASTF traffic (recording)",
                        mult=req.mult,
                        latency_pps=req.latency_pps or None,
                    )
                    events.append(note(sid, "Recording started the loaded ASTF profile"))
            else:
                by_mult: dict[str, list[int]] = {}
                for p in loaded:
                    mult = last_mult.get(sid, {}).get(p.port_id, "1")
                    by_mult.setdefault(mult, []).append(p.port_id)
                for mult, ids in by_mult.items():
                    await s.call(s.adapter.start, StartRequest(ports=ids, mult=mult))
                    act(sid, "Started traffic (recording)", ports=ids, mult=mult)
                if by_mult:
                    started = sorted(i for ids in by_mult.values() for i in ids)
                    events.append(note(sid, f"Recording started traffic on ports {started}"))
        except TrexGuiError as e:
            events.append(
                note(sid, f"Recording could not start traffic: {e.message}", EventSeverity.WARNING)
            )
        if not events:
            events.append(note(sid, "Recording: no loaded traffic to start (or already running)"))
        await hub.record(events)

    async def stop_recorded_traffic(sid: str) -> None:
        """Stop this GUI's running traffic on the server at the end of a recording."""
        s = sessions.get(sid)
        ports: list[PortInfo] = await s.call(s.adapter.get_ports)
        running = [
            p.port_id
            for p in ports
            if p.acquired and p.state in (PortState.TRANSMITTING, PortState.PAUSED)
        ]
        if not running:
            return
        await s.call(s.adapter.stop, running)
        act(sid, "Stopped traffic (recording ended)", ports=running)
        await hub.record([note(sid, f"Recording stopped traffic on ports {running}")])

    async def finish_recording(
        sid: str, why: str | None = None, final_samples: bool = True
    ) -> ReportInfo:
        if record_traffic.pop(sid, False) and sessions.is_connected(sid):
            try:
                await stop_recorded_traffic(sid)
            except TrexGuiError as e:
                await hub.record(
                    [
                        note(
                            sid,
                            f"Recording could not stop traffic: {e.message}",
                            EventSeverity.WARNING,
                        )
                    ]
                )
        if final_samples and sessions.is_connected(sid):
            # two last readings a second apart: counters of streams that just stopped settle
            # (RX lags the stop), so the report gets final per-stream loss (#31)
            for i in range(2):
                if i:
                    await asyncio.sleep(settings.report_settle)
                with contextlib.suppress(TrexGuiError):
                    await poll_server(sid)
        with contextlib.suppress(Exception):
            await check_timeref(sid)  # and at the end (#39)
        info = await asyncio.to_thread(reports.stop, sid)
        msg = f"Test report ready: {info.title}" + (f" ({why})" if why else "")
        await hub.record(
            [
                Event(
                    timestamp=time.time(),
                    severity=EventSeverity.INFO,
                    source="bridge",
                    message=msg,
                    server=sid,
                )
            ]
        )
        await push_servers()
        return info

    @app.post(
        "/api/servers/{sid}/recording",
        response_model=RecordingStatus,
        status_code=201,
        responses=errors,
    )
    async def recording_start(sid: str, body: RecordingBody) -> RecordingStatus:
        """Start recording a test on a connected server: setup now, then every second the
        counters plus events and traffic actions, until stop."""
        e = store.get(sid)
        s = sessions.get(sid)  # must be connected
        # events that happened before the start go to the log now, not into the report (#38)
        early: list[Event] = await s.call(s.adapter.pop_events)
        for ev in early:
            ev.server = sid
        await hub.record(early)
        ports: list[PortInfo] = await s.call(s.adapter.get_ports)
        state = server_state(e, sessions.connected())
        setup = Setup(
            server_name=e.name,
            host=e.host,
            sync_port=e.sync_port,
            username=e.username,
            info=s.server,
            ports=ports,
            port_groups=state.effective_port_groups,
            port_names=e.port_names(),
        )
        st = reports.start(sid, setup, body.title, body.note)
        record_traffic[sid] = body.traffic
        await check_timeref(sid)  # the clock offset at the start (#39)
        await hub.record(
            [
                Event(
                    timestamp=time.time(),
                    severity=EventSeverity.INFO,
                    source="bridge",
                    message=f"Recording started: {st.title}",
                    server=sid,
                )
            ]
        )
        if body.traffic:
            await start_loaded_traffic(sid, s, ports)
        await push_servers()
        return st

    @app.get("/api/servers/{sid}/recording", response_model=RecordingStatus, responses=errors)
    async def recording_status(sid: str) -> RecordingStatus:
        store.get(sid)
        st = reports.active(sid)
        if st is None:
            raise InvalidStateError("no recording is running on this server")
        return st

    @app.post("/api/servers/{sid}/recording/stop", response_model=ReportInfo, responses=errors)
    async def recording_stop(sid: str) -> ReportInfo:
        """Stop the recording; the report (PDF) is rendered and kept."""
        store.get(sid)
        return await finish_recording(sid)

    @app.get("/api/reports", response_model=list[ReportInfo])
    async def list_reports() -> list[ReportInfo]:
        return await asyncio.to_thread(reports.list)

    @app.get("/api/reports/{rid}", response_model=ReportInfo, responses=errors)
    async def report_info(rid: str) -> ReportInfo:
        return await asyncio.to_thread(reports.info, rid)

    @app.get(
        "/api/reports/{rid}/pdf", responses={**errors, 200: {"content": {"application/pdf": {}}}}
    )
    async def report_pdf(rid: str) -> Response:
        info = await asyncio.to_thread(reports.info, rid)
        data = await asyncio.to_thread(reports.pdf, rid)
        name = re.sub(r"[^A-Za-z0-9._-]+", "_", f"{info.title}_{info.id}").strip("_")
        return Response(
            content=data,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{name}.pdf"'},
        )

    @app.delete("/api/reports/{rid}", status_code=204, responses=errors)
    async def report_delete(rid: str) -> None:
        await asyncio.to_thread(reports.delete, rid)

    # --- TRex daemon (#30): start/stop TRex in STL or ASTF mode ---------------------------
    @app.get("/api/servers/{sid}/daemon", response_model=DaemonStatus, responses=errors)
    async def daemon_status(sid: str) -> DaemonStatus:
        """State of TRex on the host, asked from its trex_daemon_server now."""
        st = await refresh_daemon(store.get(sid))
        await push_servers()
        return st

    @app.post("/api/servers/{sid}/daemon/start", response_model=ServerState, responses=errors)
    async def daemon_start(sid: str, body: DaemonStartBody) -> ServerState:
        """Start TRex through its daemon in STL or ASTF mode, then (by default) connect."""
        e = store.get(sid)
        d = daemon_of(e)
        mode = body.mode or (e.daemon.mode if e.daemon else "STL")
        try:
            await asyncio.to_thread(d.start, mode, settings.daemon_start_timeout)
        finally:
            await refresh_daemon(e)
            await push_servers()
        await hub.record(
            [
                Event(
                    timestamp=time.time(),
                    severity=EventSeverity.INFO,
                    source="bridge",
                    message=f"TRex started in {mode} mode",
                    server=sid,
                )
            ]
        )
        if body.connect:
            # the daemon reports "running" a moment before TRex answers RPC: retry briefly
            deadline = time.monotonic() + 30
            while True:
                try:
                    await sessions.connect(sid, e.connection())
                    store.touch_connected(sid)
                    break
                except (ConnectionFailedError, ApiTimeoutError):
                    if time.monotonic() > deadline:
                        raise
                    await asyncio.sleep(1)
            await push_servers()
        return server_state(store.get(sid), sessions.connected())

    @app.post("/api/servers/{sid}/daemon/stop", response_model=ServerState, responses=errors)
    async def daemon_stop(sid: str) -> ServerState:
        """Stop TRex on the host. This GUI disconnects first (its traffic stops, its ports
        are released); other users' sessions end with TRex."""
        e = store.get(sid)
        d = daemon_of(e)
        if reports.active(sid):
            await finish_recording(sid, "TRex was stopped")
        if sessions.is_connected(sid):
            with contextlib.suppress(TrexGuiError):
                await sessions.disconnect(sid)
        try:
            await asyncio.to_thread(d.stop)
        finally:
            await refresh_daemon(e)
            await push_servers()
        await hub.record(
            [
                Event(
                    timestamp=time.time(),
                    severity=EventSeverity.INFO,
                    source="bridge",
                    message="TRex stopped",
                    server=sid,
                )
            ]
        )
        return server_state(store.get(sid), sessions.connected())

    @app.post("/api/servers/{sid}/daemon/restart", response_model=ServerState, responses=errors)
    async def daemon_restart(sid: str, body: DaemonStartBody) -> ServerState:
        """Stop TRex and start it again, for example to apply a changed TRex config (#51).
        Like stop: this GUI disconnects first, all traffic stops and every session on TRex
        ends. Mode: the given one, else the mode TRex runs in now, else the entry's mode."""
        e = store.get(sid)
        st = await refresh_daemon(e)
        if not st.reachable:
            raise DaemonUnreachableError(st.message or f"{e.name}: TRex daemon not reachable")
        mode = body.mode or st.mode or (e.daemon.mode if e.daemon else "STL")
        if st.running:
            await daemon_stop(sid)
        return await daemon_start(sid, DaemonStartBody(mode=mode, connect=body.connect))

    @app.get("/api/servers/{sid}/daemon/log", response_model=DaemonLog, responses=errors)
    async def daemon_log(sid: str) -> DaemonLog:
        """TRex's own output (startup, errors) as the daemon keeps it."""
        return DaemonLog(log=await asyncio.to_thread(daemon_of(store.get(sid)).log))

    # --- TRex platform config (#41): made in the GUI, pushed by the daemon at start ----------
    yaml_body = {
        "requestBody": {
            "required": True,
            "content": {"application/yaml": {"schema": {"type": "string"}}},
        }
    }

    @app.post("/api/trex-config/check", response_model=TrexConfigCheck, responses=errors)
    async def trex_config_check(body: TrexConfigBody) -> TrexConfigCheck:
        """Check a config and make its trex_cfg.yaml (for the review step and the export)."""
        if body.config is None:
            raise InvalidTrexConfigError("no config given")
        return check(parse_config(body.config))

    @app.post(
        "/api/trex-config/parse",
        response_model=TrexConfigCheck,
        responses=errors,
        openapi_extra=yaml_body,
    )
    async def trex_config_parse(request: Request) -> TrexConfigCheck:
        """Read a trex_cfg.yaml (an imported file, or the YAML edited by hand)."""
        raw = await request.body()
        if len(raw) > PARSE_LIMIT:
            raise InvalidTrexConfigError(f"the file is larger than {PARSE_LIMIT // 1024} KiB")
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError as e:
            raise InvalidTrexConfigError("the file is not text (UTF-8)") from e
        return check(parse_yaml(text))

    @app.get(
        "/api/servers/{sid}/trex-config/devices",
        response_model=list[NicInfo],
        responses=errors,
    )
    async def trex_config_devices(sid: str) -> list[NicInfo]:
        """The network cards of the TRex host, as its daemon sees them."""
        return await asyncio.to_thread(daemon_of(store.get(sid)).devices)

    @app.get("/api/servers/{sid}/trex-config/host", response_model=HostTrexConfig, responses=errors)
    async def trex_config_host(sid: str) -> HostTrexConfig:
        """The config file on the TRex host (default /etc/trex_cfg.yaml), if there is one."""
        return await asyncio.to_thread(daemon_of(store.get(sid)).host_config)

    @app.put("/api/servers/{sid}/trex-config", response_model=ServerState, responses=errors)
    async def trex_config_set(sid: str, body: TrexConfigBody) -> ServerState:
        """Keep a config for this server; each start pushes it to the host. ``null`` goes back
        to the host's own file. Turns on the daemon settings if they are off."""
        e = store.get(sid)
        cfg = parse_config(body.config) if body.config is not None else None
        if cfg is not None:
            try:
                cfg.check_ports(e.sync_port, e.async_port)
            except ValueError as err:
                raise InvalidTrexConfigError(str(err)) from None
        daemon = (e.daemon or DaemonSettings()).model_copy(update={"trex_config": cfg})
        e = store.update(sid, ServerEntryIn(**{**e.model_dump(), "daemon": daemon}))
        old = daemon_cache.get(sid)
        if old is not None and old.reachable:
            source = "gui" if cfg is not None else None  # None: asked again at the next refresh
            daemon_cache[sid] = old.model_copy(update={"config": source})
        await hub.record(
            [
                Event(
                    timestamp=time.time(),
                    severity=EventSeverity.INFO,
                    source="bridge",
                    message="TRex config saved; the next start of TRex uses it"
                    if cfg is not None
                    else "TRex config removed; TRex uses the config file of the host",
                    server=sid,
                )
            ]
        )
        await push_servers()
        return server_state(e, sessions.connected())

    @app.get(
        "/api/servers/{sid}/trex-config/export",
        responses={200: {"content": {"application/yaml": {}}}, **errors},
    )
    async def trex_config_export(sid: str) -> Response:
        """This server's config as a trex_cfg.yaml file."""
        e = store.get(sid)
        if e.daemon is None or e.daemon.trex_config is None:
            raise InvalidStateError(f"{e.name}: no TRex config is kept in the GUI")
        safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", e.name).strip("_") or "server"
        return Response(
            render_yaml(e.daemon.trex_config, f"server {e.name} ({e.host})"),
            media_type="application/yaml",
            headers={"Content-Disposition": f'attachment; filename="trex_cfg-{safe}.yaml"'},
        )

    @app.put("/api/servers/{sid}/port-groups", response_model=ServerState, responses=errors)
    async def set_port_groups(sid: str, body: PortGroupsBody) -> ServerState:
        """Define the server's port groups (#21); ``groups: null`` = TRex's default pairs.
        Port numbers are checked against the server's port count while it is connected."""
        live = sessions.connected()
        count = live[sid].server.port_count if sid in live and live[sid].server else None
        entry = store.set_port_groups(sid, body.groups, count)
        await push_servers()
        return server_state(entry, sessions.connected())

    @app.put(
        "/api/servers/{sid}/ports/{port}/settings", response_model=ServerState, responses=errors
    )
    async def set_port_settings(sid: str, port: int, body: PortSettingsBody) -> ServerState:
        """Name a port (#25) or switch LLDP/CDP discovery on or off for it (#26). Stored with
        the server entry; discovery starts on the next tick once this GUI owns the port."""
        live = sessions.connected()
        count = live[sid].server.port_count if sid in live and live[sid].server else None
        changes = body.model_dump(include=body.model_fields_set)
        if changes.get("discovery") is None:
            changes.pop("discovery", None)
        entry = store.set_port_settings(sid, port, changes, count)
        await discovery_server(sid)
        await push_servers()
        return server_state(entry, sessions.connected())

    async def call(sid: str, fn_name: str, *args: Any, **kwargs: Any) -> Any:
        store.get(sid)
        s = sessions.get(sid)
        return await s.call(getattr(s.adapter, fn_name), *args, **kwargs)

    # --- ports ------------------------------------------------------------------------
    @app.get("/api/servers/{sid}/ports", response_model=list[PortInfo], responses=errors)
    async def get_ports(sid: str) -> list[PortInfo]:
        return await call(sid, "get_ports")

    @app.post("/api/servers/{sid}/ports/acquire", status_code=204, responses=errors)
    async def acquire(sid: str, body: AcquireBody) -> None:
        await call(sid, "acquire", body.ports, force=body.force)
        await discovery_server(sid)

    @app.post("/api/servers/{sid}/ports/release", status_code=204, responses=errors)
    async def release(sid: str, body: PortsBody) -> None:
        await call(sid, "release", body.ports)

    @app.post("/api/servers/{sid}/ports/reset", status_code=204, responses=errors)
    async def reset(sid: str, body: PortsBody) -> None:
        await call(sid, "reset", body.ports)
        forget_rate(sid, body.ports)

    @app.post("/api/servers/{sid}/ports/service-mode", status_code=204, responses=errors)
    async def service_mode(sid: str, body: ServiceModeBody) -> None:
        await call(sid, "set_service_mode", body.ports, body.enabled)

    # --- host network from DHCP (#50) --------------------------------------------------
    @app.get("/api/servers/{sid}/host-network", response_model=HostNetworkView, responses=errors)
    async def host_network(sid: str) -> HostNetworkView:
        """IP addresses and DHCP leases of the TRex host (the helper on the host writes them,
        the daemon gives them) and, per TRex port, if TRex can send with the host's address
        of the same interface."""
        net = await asyncio.to_thread(daemon_of(store.get(sid)).host_network)
        ports = await call(sid, "get_ports") if sessions.is_connected(sid) else []
        return HostNetworkView(
            network=net, ports=port_verdicts(net, ports) if net.available else []
        )

    @app.post("/api/servers/{sid}/ports/ipv4", status_code=204, responses=errors)
    async def port_ipv4(sid: str, body: PortIpv4Body) -> None:
        """Give a port an IPv4 address and a next hop (L3 mode, #50)."""
        src, dst = str(body.src_ipv4), str(body.dst_ipv4)
        await call(sid, "set_port_ipv4", body.port, src, dst)
        await hub.record(
            [
                Event(
                    timestamp=time.time(),
                    severity=EventSeverity.INFO,
                    source="bridge",
                    message=f"Port {body.port}: IPv4 address {src}, next hop {dst} (L3 mode)",
                    server=sid,
                )
            ]
        )

    # --- traffic ----------------------------------------------------------------------
    @app.post("/api/servers/{sid}/traffic/profile", status_code=204, responses=errors)
    async def load_profile(sid: str, body: ProfileRequest) -> None:
        await call(sid, "load_profile", body)
        forget_rate(sid, body.ports)  # a new profile: the last rate belonged to the old one
        act(
            sid,
            f"Loaded profile {os.path.basename(body.path)}",
            path=body.path,
            ports=body.ports,
            tunables=body.tunables,
            directions=body.directions,
        )

    @app.post("/api/servers/{sid}/traffic/remove-streams", status_code=204, responses=errors)
    async def remove_streams(sid: str, body: PortsBody) -> None:
        await call(sid, "remove_all_streams", body.ports)
        forget_rate(sid, body.ports)
        act(sid, "Removed all streams / cleared the profile", ports=body.ports)

    async def clear_before_start(sid: str, ports: list[int] | None) -> None:
        """#43: each start begins with counters at zero, so old errors and losses don't show
        as results of the new run. Not during a recording: its report compares the first and
        the last sample of the pg_id and ASTF counters, and a reset would break that. STL
        pg_id statistics are server-wide: clear them only when no other port sends."""
        if reports.active(sid):
            await hub.record([note(sid, "Counters not cleared at start: a recording is running")])
            return
        pgids = True
        if ports is not None:
            others = await call(sid, "get_ports")
            pgids = not any(
                p.state in (PortState.TRANSMITTING, PortState.PAUSED)
                for p in others
                if p.port_id not in ports
            )
        await call(sid, "clear_stats", ports, pgids=pgids)
        which = "all ports" if ports is None else f"ports {sorted(ports)}"
        kept = "" if pgids else "; pg_id statistics kept (other ports send)"
        await hub.record([note(sid, f"Counters cleared before the start ({which}{kept})")])

    @app.post("/api/servers/{sid}/traffic/start", status_code=204, responses=errors)
    async def start(sid: str, body: StartRequest) -> None:
        store.get(sid)
        astf = sessions.get(sid).adapter.mode == "ASTF"  # one profile for all ports
        await clear_before_start(sid, None if astf else body.ports)
        await call(sid, "start", body)
        for p in body.ports:  # the rate a recording restarts this port with (#33)
            last_mult.setdefault(sid, {})[p] = body.mult
        act(
            sid,
            "Started traffic",
            ports=body.ports,
            mult=body.mult,
            duration=body.duration if body.duration > 0 else None,
            force=body.force or None,
        )

    @app.post("/api/servers/{sid}/traffic/stop", status_code=204, responses=errors)
    async def stop(sid: str, body: StopBody) -> None:
        """Stop traffic; ``force`` also stops ports owned by others (takeover, #16)."""
        await call(sid, "stop", body.ports, force=body.force)
        act(sid, "Stopped traffic", ports=body.ports, takeover=body.force or None)

    @app.post("/api/servers/{sid}/astf/start", status_code=204, responses=errors)
    async def astf_start(sid: str, body: AstfStartRequest) -> None:
        """Start the loaded ASTF profile on all ports (#8)."""
        await clear_before_start(sid, None)
        await call(sid, "start_astf", body)
        last_astf[sid] = body
        act(
            sid,
            "Started ASTF traffic",
            mult=body.mult,
            duration=body.duration if body.duration > 0 else None,
            latency_pps=body.latency_pps or None,
            nc=body.nc or None,
            ipv6=body.ipv6 or None,
        )

    @app.get("/api/servers/{sid}/astf/stats", response_model=AstfStats, responses=errors)
    async def astf_stats(sid: str) -> AstfStats:
        """Client/server flow counters and latency of an ASTF server (#8)."""
        return await call(sid, "get_astf_stats")

    @app.post("/api/servers/{sid}/traffic/pause", status_code=204, responses=errors)
    async def pause(sid: str, body: PortsBody) -> None:
        await call(sid, "pause", body.ports)
        act(sid, "Paused traffic", ports=body.ports)

    @app.post("/api/servers/{sid}/traffic/resume", status_code=204, responses=errors)
    async def resume(sid: str, body: PortsBody) -> None:
        await call(sid, "resume", body.ports)
        act(sid, "Resumed traffic", ports=body.ports)

    @app.post("/api/servers/{sid}/traffic/update", status_code=204, responses=errors)
    async def update(sid: str, body: UpdateBody) -> None:
        await call(sid, "update", body.ports, body.mult, force=body.force)
        for p in body.ports:  # a recording restarts with the rate the user ended at (#33)
            if p in last_mult.get(sid, {}):
                last_mult[sid][p] = body.mult
        act(sid, "Changed the rate", ports=body.ports, mult=body.mult)

    # --- telemetry --------------------------------------------------------------------
    @app.get(
        "/api/servers/{sid}/stats",
        response_model=StatsSnapshot,
        response_model_by_alias=True,
        responses=errors,
    )
    async def get_stats(sid: str) -> StatsSnapshot:
        return await call(sid, "get_stats")

    @app.get("/api/servers/{sid}/stats/pgids", response_model=PgidStats, responses=errors)
    async def get_pgid_stats(sid: str) -> PgidStats:
        return await call(sid, "get_pgid_stats")

    @app.post("/api/servers/{sid}/stats/clear", status_code=204, responses=errors)
    async def clear_stats(sid: str, body: StatsClearBody) -> None:
        await call(sid, "clear_stats", body.ports)
        act(sid, "Cleared the counters", ports=body.ports)

    # --- shared: profiles and events ----------------------------------------------------
    library = ProfileLibrary(settings.profile_sources)

    @app.get("/api/profiles", response_model=ProfileCatalog)
    async def list_profiles() -> ProfileCatalog:
        """TRex example profiles and custom folders, read statically (#15)."""
        return await asyncio.to_thread(library.scan)

    @app.get("/api/events", response_model=list[Event])
    async def get_events() -> list[Event]:
        return list(hub.events)

    @app.post("/api/events/clear", status_code=204)
    async def clear_events() -> None:
        hub.events.clear()

    @app.websocket("/api/ws")
    async def ws(websocket: WebSocket) -> None:
        if not _token_ok(websocket.query_params.get("token")):
            await websocket.close(code=4401)
            return
        await websocket.accept()
        hub.clients.add(websocket)
        try:
            await websocket.send_json(
                {
                    "type": "hello",
                    "data": {"version": __version__, "interval": settings.stats_interval},
                }
            )
            await websocket.send_json(
                {"type": "servers", "data": [s.model_dump(mode="json") for s in server_states()]}
            )
            while True:
                await websocket.receive_text()  # keep-alive; client messages are ignored
        except WebSocketDisconnect:
            pass
        finally:
            hub.clients.discard(websocket)

    if settings.static_dir and (settings.static_dir / "index.html").is_file():
        app.mount("/", StaticFiles(directory=settings.static_dir, html=True), name="ui")

    return app


def _error_event(
    source: str, message: str, code: str | None = None, server: str | None = None
) -> Event:
    return Event(
        timestamp=time.time(),
        severity=EventSeverity.ERROR,
        source=source,
        message=f"[{code}] {message}" if code else message,
        server=server,
    )
