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
