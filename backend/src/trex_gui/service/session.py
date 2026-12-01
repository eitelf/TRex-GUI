"""Session: owns one adapter and runs every call on one dedicated worker thread.

The TRex client is synchronous and not thread-safe (D-006), so all adapter calls are
serialised here. Async callers ``await session.call(...)``.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
from collections.abc import Callable
from typing import Any, TypeVar

from ..adapter import TrexAdapter
from ..adapter.models import ConnectionConfig, ServerInfo

T = TypeVar("T")


class Session:
    def __init__(self, adapter: TrexAdapter, name: str = "trex-session") -> None:
        self.adapter = adapter
        self._executor = concurrent.futures.ThreadPoolExecutor(
            max_workers=1, thread_name_prefix=name
        )
        self.config: ConnectionConfig | None = None
        self.server: ServerInfo | None = None

    def submit(
        self, fn: Callable[..., T], *args: Any, **kwargs: Any
    ) -> concurrent.futures.Future[T]:
        return self._executor.submit(fn, *args, **kwargs)

    async def call(self, fn: Callable[..., T], *args: Any, **kwargs: Any) -> T:
        return await asyncio.wrap_future(self.submit(fn, *args, **kwargs))

    @property
    def worker_thread_names(self) -> set[str]:
        return {t.name for t in self._executor._threads}  # for tests/diagnostics

    async def connect(self, config: ConnectionConfig) -> ServerInfo:
        server = await self.call(self.adapter.connect, config)
        self.config, self.server = config, server
        return server

    async def disconnect(self) -> None:
        try:
            await self.call(self.adapter.disconnect)
        finally:
            self.config, self.server = None, None

    def close(self) -> None:
        try:
            if self.adapter.is_connected():
                self.submit(self.adapter.disconnect).result(timeout=10)
        except Exception:  # best effort on shutdown
            pass
        self._executor.shutdown(wait=False, cancel_futures=True)


class SessionManager:
    """Several TRex servers connected at the same time (#18, D-019): one Session (adapter +
    worker thread) per saved server id. Sessions never share threads, so a slow or stuck
    server cannot block the others."""

    def __init__(
        self,
        adapter_factory: Callable[[], TrexAdapter],
        mode_factories: dict[str, Callable[[], TrexAdapter]] | None = None,
    ) -> None:
        self._factory = adapter_factory
        # adapters per TRex mode (#8): used when the server runs another mode than STL
        self._mode_factories = mode_factories or {}
        self._sessions: dict[str, Session] = {}

    def get(self, server_id: str) -> Session:
        from ..adapter import NotConnectedError

        s = self._sessions.get(server_id)
        if s is None or not s.adapter.is_connected():
            raise NotConnectedError("this server is not connected")
        return s

    def connected(self) -> dict[str, Session]:
        return {k: s for k, s in self._sessions.items() if s.adapter.is_connected()}

    def is_connected(self, server_id: str) -> bool:
        s = self._sessions.get(server_id)
        return s is not None and s.adapter.is_connected()

    async def connect(self, server_id: str, config: ConnectionConfig) -> ServerInfo:
        old = self._sessions.pop(server_id, None)
        if old is not None:
            await asyncio.get_running_loop().run_in_executor(None, old.close)
        from ..adapter import ServerModeError

        factory = self._factory
        for _ in range(2):  # STL first; on "server runs ASTF" once more with the ASTF adapter
            session = Session(factory(), name=f"trex-{server_id}")
            try:
                info = await session.connect(config)
            except ServerModeError as e:
                await asyncio.get_running_loop().run_in_executor(None, session.close)
                other = self._mode_factories.get(e.server_mode)
                if other is None or other is factory:
                    raise
                factory = other
                continue
            except BaseException:
                await asyncio.get_running_loop().run_in_executor(None, session.close)
                raise
            self._sessions[server_id] = session
            return info
        raise AssertionError("unreachable")

    async def disconnect(self, server_id: str) -> None:
        s = self._sessions.pop(server_id, None)
        if s is None:
            return
        try:
            await s.disconnect()
        finally:
            await asyncio.get_running_loop().run_in_executor(None, s.close)

    def close_all(self) -> None:
        for s in self._sessions.values():
            s.close()
        self._sessions.clear()
