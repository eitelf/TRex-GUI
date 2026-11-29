"""Local bridge API (REST + WebSocket) between the web UI and the adapter (D-002, D-006, D-007).

The UI talks only to this API, never to TRex directly.
"""

from __future__ import annotations

import asyncio
import contextlib
import hmac
import ipaddress
import logging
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
    ConnectionConfig,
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
from .session import Session

log = logging.getLogger("trex_gui.bridge")

# TrexGuiError.code -> HTTP status
HTTP_STATUS = {
    "not_connected": 409,
    "connection_failed": 502,
    "client_not_found": 503,
    "timeout": 504,
    "api_version_mismatch": 502,
    "port_not_acquired": 409,
    "port_owned": 409,
    "invalid_profile": 422,
    "invalid_state": 409,
    "trex_error": 502,
}


@dataclass
class BridgeSettings:
    stats_interval: float = 1.0  # seconds between WebSocket pushes (default 1 Hz)
    token: str | None = None  # required when the bridge listens beyond loopback (D-007)
    static_dir: Path | None = None  # built UI (frontend/dist)
    event_history: int = 500
    # profile library (#15): (label, folder) pairs, e.g. TRex examples + custom folders
    profile_sources: list[tuple[str, Path]] = field(default_factory=list)


# --- request bodies -------------------------------------------------------------------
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


class SessionState(BaseModel):
    connected: bool
    server: ServerInfo | None = None
    config: ConnectionConfig | None = None
    bridge_version: str = __version__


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


class Hub:
    """Fan-out of stats/events/ports to connected WebSocket clients."""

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
    adapter_factory: Callable[[], TrexAdapter], settings: BridgeSettings | None = None
) -> FastAPI:
    settings = settings or BridgeSettings()
    session = Session(adapter_factory())
    hub = Hub(settings.event_history)

    async def poll_once() -> None:
        if not session.adapter.is_connected():
            return
        try:
            stats: StatsSnapshot = await session.call(session.adapter.get_stats)
            ports: list[PortInfo] = await session.call(session.adapter.get_ports)
            pgids: PgidStats = await session.call(session.adapter.get_pgid_stats)
            events: list[Event] = await session.call(session.adapter.pop_events)
        except TrexGuiError as e:
            await hub.record([_error_event("bridge", e.message)])
            return
        await hub.broadcast({"type": "stats", "data": stats.model_dump(mode="json", by_alias=True)})
        await hub.broadcast({"type": "ports", "data": [p.model_dump(mode="json") for p in ports]})
        await hub.broadcast({"type": "pgids", "data": pgids.model_dump(mode="json")})
        await hub.record(events)

    async def poller() -> None:
        while True:
            await asyncio.sleep(settings.stats_interval)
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
            await asyncio.get_running_loop().run_in_executor(None, session.close)

    app = FastAPI(
        title="TRex GUI bridge",
        version=__version__,
        openapi_url="/api/openapi.json",
        docs_url="/api/docs",
        redoc_url=None,
        lifespan=lifespan,
    )
    app.state.session = session
    app.state.hub = hub
    app.state.settings = settings
    app.state.poll_once = poll_once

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
        action = request.url.path.removeprefix("/api/")
        await hub.record([_error_event("api", f"{action}: {exc.message}", exc.code)])
        return JSONResponse(
            ErrorBody(code=exc.code, message=exc.message).model_dump(),
            status_code=HTTP_STATUS.get(exc.code, 502),
        )

    errors: dict[int | str, dict[str, Any]] = {409: {"model": ErrorBody}, 502: {"model": ErrorBody}}
    a = session.adapter

    # --- session ----------------------------------------------------------------------
    @app.get("/api/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    @app.get("/api/session", response_model=SessionState)
    async def get_session() -> SessionState:
        return SessionState(
            connected=a.is_connected(), server=session.server, config=session.config
        )

    @app.post("/api/session/connect", response_model=ServerInfo, responses=errors)
    async def connect(cfg: ConnectionConfig) -> ServerInfo:
        return await session.connect(cfg)

    @app.post("/api/session/disconnect", status_code=204)
    async def disconnect() -> None:
        await session.disconnect()

    # --- ports ------------------------------------------------------------------------
    @app.get("/api/ports", response_model=list[PortInfo], responses=errors)
    async def get_ports() -> list[PortInfo]:
        return await session.call(a.get_ports)

    @app.post("/api/ports/acquire", status_code=204, responses=errors)
    async def acquire(body: AcquireBody) -> None:
        await session.call(a.acquire, body.ports, force=body.force)

    @app.post("/api/ports/release", status_code=204, responses=errors)
    async def release(body: PortsBody) -> None:
        await session.call(a.release, body.ports)

    @app.post("/api/ports/reset", status_code=204, responses=errors)
    async def reset(body: PortsBody) -> None:
        await session.call(a.reset, body.ports)

    @app.post("/api/ports/service-mode", status_code=204, responses=errors)
    async def service_mode(body: ServiceModeBody) -> None:
        await session.call(a.set_service_mode, body.ports, body.enabled)

    # --- traffic ----------------------------------------------------------------------
    @app.post("/api/traffic/profile", status_code=204, responses=errors)
    async def load_profile(body: ProfileRequest) -> None:
        await session.call(a.load_profile, body)

    @app.post("/api/traffic/remove-streams", status_code=204, responses=errors)
    async def remove_streams(body: PortsBody) -> None:
        await session.call(a.remove_all_streams, body.ports)

    @app.post("/api/traffic/start", status_code=204, responses=errors)
    async def start(body: StartRequest) -> None:
        await session.call(a.start, body)

    @app.post("/api/traffic/stop", status_code=204, responses=errors)
    async def stop(body: StopBody) -> None:
        """Stop traffic; ``force`` also stops ports owned by others (takeover, #16)."""
        await session.call(a.stop, body.ports, force=body.force)

    @app.post("/api/traffic/pause", status_code=204, responses=errors)
    async def pause(body: PortsBody) -> None:
        await session.call(a.pause, body.ports)

    @app.post("/api/traffic/resume", status_code=204, responses=errors)
    async def resume(body: PortsBody) -> None:
        await session.call(a.resume, body.ports)

    @app.post("/api/traffic/update", status_code=204, responses=errors)
    async def update(body: UpdateBody) -> None:
        await session.call(a.update, body.ports, body.mult, force=body.force)

    # --- telemetry --------------------------------------------------------------------
    @app.get(
        "/api/stats", response_model=StatsSnapshot, response_model_by_alias=True, responses=errors
    )
    async def get_stats() -> StatsSnapshot:
        return await session.call(a.get_stats)

    @app.post("/api/stats/clear", status_code=204, responses=errors)
    async def clear_stats(body: StatsClearBody) -> None:
        await session.call(a.clear_stats, body.ports)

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

    @app.get("/api/stats/pgids", response_model=PgidStats, responses=errors)
    async def get_pgid_stats() -> PgidStats:
        return await session.call(a.get_pgid_stats)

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
            while True:
                await websocket.receive_text()  # keep-alive; client messages are ignored
        except WebSocketDisconnect:
            pass
        finally:
            hub.clients.discard(websocket)

    if settings.static_dir and (settings.static_dir / "index.html").is_file():
        app.mount("/", StaticFiles(directory=settings.static_dir, html=True), name="ui")

    return app


def _error_event(source: str, message: str, code: str | None = None) -> Event:
    return Event(
        timestamp=time.time(),
        severity=EventSeverity.ERROR,
        source=source,
        message=f"[{code}] {message}" if code else message,
    )
