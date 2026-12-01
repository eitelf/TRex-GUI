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
import logging
import re
import time
from collections import deque
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .. import __version__
from ..adapter import TrexAdapter, TrexGuiError
from ..adapter.models import (
    AstfStartRequest,
    AstfStats,
    DiscoveryIdentity,
    Event,
    EventSeverity,
    PgidStats,
    PortInfo,
    ProfileRequest,
    ServerInfo,
    StartRequest,
    StatsSnapshot,
)
from ..profiles import ProfileCatalog, ProfileLibrary
from ..servers import (
    PortGroup,
    ServerEntry,
    ServerEntryIn,
    ServerStore,
    default_port_groups,
)
from .session import SessionManager

log = logging.getLogger("trex_gui.bridge")

# TrexGuiError.code -> HTTP status
HTTP_STATUS = {
    "not_connected": 409,
    "server_mode": 409,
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


# --- request / response bodies --------------------------------------------------------
class PortsBody(BaseModel):
    ports: list[int] = Field(min_length=1)


class AcquireBody(PortsBody):
    force: bool = False


class StopBody(PortsBody):
    force: bool = False


class ServiceModeBody(PortsBody):
    enabled: bool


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
) -> FastAPI:
    """``adapter_factory`` makes the STL adapter; ``mode_factories`` the adapters for other
    TRex modes ({"ASTF": ...}), used when a server answers that it runs that mode (#8)."""
    settings = settings or BridgeSettings()
    store = ServerStore(settings.servers_file)
    # seed entries are added when no entry of that name exists (e.g. a new demo server)
    known = {e.name.casefold() for e in store.list()}
    for seed in settings.seed_servers:
        if seed.name.casefold() not in known:
            store.create(seed)
    sessions = SessionManager(adapter_factory, mode_factories)
    hub = Hub(settings.event_history)

    def server_state(e: ServerEntry, live: dict) -> ServerState:
        info = live[e.id].server if e.id in live else None
        effective = e.port_groups
        if effective is None:
            effective = default_port_groups(info.port_count) if info else []
        return ServerState(
            **e.model_dump(), connected=e.id in live, info=info, effective_port_groups=effective
        )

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
        if s.adapter.mode == "ASTF":  # flow counters and latency (#8)
            try:
                astf: AstfStats = await s.call(s.adapter.get_astf_stats)
            except TrexGuiError as e:
                await hub.record([_error_event("bridge", e.message, server=server_id)])
            else:
                await hub.broadcast({"type": "astf", **tag, "data": astf.model_dump(mode="json")})
        for ev in events:
            ev.server = server_id
        await hub.record(events)

    async def poll_once() -> None:
        # servers are polled concurrently: each has its own worker thread (D-019)
        ids = list(sessions.connected())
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
        wanted = e.discovery_ports()
        if not wanted and server_id not in discovery_used:
            return
        s = sessions.get(server_id)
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

    async def poller() -> None:
        next_discovery = 0.0
        while True:
            await asyncio.sleep(settings.stats_interval)
            if time.monotonic() >= next_discovery:
                next_discovery = time.monotonic() + settings.discovery_interval
                try:
                    await discovery_once()
                except Exception:
                    log.exception("discovery tick failed")
            if hub.clients:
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
        await sessions.disconnect(sid)
        await push_servers()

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

    @app.post("/api/servers/{sid}/ports/service-mode", status_code=204, responses=errors)
    async def service_mode(sid: str, body: ServiceModeBody) -> None:
        await call(sid, "set_service_mode", body.ports, body.enabled)

    # --- traffic ----------------------------------------------------------------------
    @app.post("/api/servers/{sid}/traffic/profile", status_code=204, responses=errors)
    async def load_profile(sid: str, body: ProfileRequest) -> None:
        await call(sid, "load_profile", body)

    @app.post("/api/servers/{sid}/traffic/remove-streams", status_code=204, responses=errors)
    async def remove_streams(sid: str, body: PortsBody) -> None:
        await call(sid, "remove_all_streams", body.ports)

    @app.post("/api/servers/{sid}/traffic/start", status_code=204, responses=errors)
    async def start(sid: str, body: StartRequest) -> None:
        await call(sid, "start", body)

    @app.post("/api/servers/{sid}/traffic/stop", status_code=204, responses=errors)
    async def stop(sid: str, body: StopBody) -> None:
        """Stop traffic; ``force`` also stops ports owned by others (takeover, #16)."""
        await call(sid, "stop", body.ports, force=body.force)

    @app.post("/api/servers/{sid}/astf/start", status_code=204, responses=errors)
    async def astf_start(sid: str, body: AstfStartRequest) -> None:
        """Start the loaded ASTF profile on all ports (#8)."""
        await call(sid, "start_astf", body)

    @app.get("/api/servers/{sid}/astf/stats", response_model=AstfStats, responses=errors)
    async def astf_stats(sid: str) -> AstfStats:
        """Client/server flow counters and latency of an ASTF server (#8)."""
        return await call(sid, "get_astf_stats")

    @app.post("/api/servers/{sid}/traffic/pause", status_code=204, responses=errors)
    async def pause(sid: str, body: PortsBody) -> None:
        await call(sid, "pause", body.ports)

    @app.post("/api/servers/{sid}/traffic/resume", status_code=204, responses=errors)
    async def resume(sid: str, body: PortsBody) -> None:
        await call(sid, "resume", body.ports)

    @app.post("/api/servers/{sid}/traffic/update", status_code=204, responses=errors)
    async def update(sid: str, body: UpdateBody) -> None:
        await call(sid, "update", body.ports, body.mult, force=body.force)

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
