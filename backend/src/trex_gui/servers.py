"""Server database (#18): saved TRex servers with a human name, stored by the bridge so every
user of this GUI sees the same list (central dashboard, D-019).

Stored as JSON in the data directory (``servers.json``), written atomically. Small by nature
(tens of entries), so a JSON file beats a database dependency.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import threading
import time
import uuid
from pathlib import Path

from pydantic import BaseModel, Field, field_validator

from .adapter.errors import NameConflictError, ServerNotFoundError
from .adapter.models import ConnectionConfig

log = logging.getLogger("trex_gui.servers")
FILE_VERSION = 1


class ServerEntryIn(BaseModel):
    """What the user defines for a server."""

    name: str = Field(min_length=1, max_length=64, description="human name, unique")
    host: str = Field(min_length=1, max_length=253)
    sync_port: int = Field(4501, ge=1, le=65535)
    async_port: int = Field(4500, ge=1, le=65535)
    username: str = Field("trex-gui", min_length=1, max_length=64)
    sync_timeout: float | None = Field(None, gt=0, le=600)

    @field_validator("name", "host", "username")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("must not be empty")
        return v

    def connection(self) -> ConnectionConfig:
        return ConnectionConfig(
            host=self.host,
            sync_port=self.sync_port,
            async_port=self.async_port,
            username=self.username,
            sync_timeout=self.sync_timeout,
            async_timeout=self.sync_timeout,
        )


class ServerEntry(ServerEntryIn):
    id: str
    created_at: float
    last_connected_at: float | None = None


class ServerStore:
    """Thread-safe CRUD over the JSON file. ``path=None`` keeps everything in memory (tests)."""

    def __init__(self, path: Path | None) -> None:
        self.path = path
        self._lock = threading.Lock()
        self._entries: dict[str, ServerEntry] = {}
        self._load()

    # --- persistence ----------------------------------------------------------------------
    def _load(self) -> None:
        if self.path is None or not self.path.is_file():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            for item in raw.get("servers", []):
                e = ServerEntry.model_validate(item)
                self._entries[e.id] = e
        except (OSError, ValueError) as e:
            backup = self.path.with_suffix(f".broken-{int(time.time())}.json")
            log.error("cannot read %s (%s); moved it to %s and started empty", self.path, e, backup)
            with contextlib.suppress(OSError):
                self.path.replace(backup)
            self._entries = {}

    def _save(self) -> None:
        if self.path is None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "version": FILE_VERSION,
            "servers": [e.model_dump(mode="json") for e in self._entries.values()],
        }
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)  # atomic on every OS

    # --- CRUD -----------------------------------------------------------------------------
    def list(self) -> list[ServerEntry]:
        with self._lock:
            return sorted(self._entries.values(), key=lambda e: e.name.lower())

    def get(self, server_id: str) -> ServerEntry:
        with self._lock:
            try:
                return self._entries[server_id]
            except KeyError:
                raise ServerNotFoundError(f"no saved server with id {server_id!r}") from None

    def _check_name(self, name: str, own_id: str | None = None) -> None:
        for e in self._entries.values():
            if e.id != own_id and e.name.casefold() == name.casefold():
                raise NameConflictError(f"a server named {name!r} already exists")

    def create(self, data: ServerEntryIn) -> ServerEntry:
        with self._lock:
            self._check_name(data.name)
            entry = ServerEntry(
                id=uuid.uuid4().hex[:12], created_at=time.time(), **data.model_dump()
            )
            self._entries[entry.id] = entry
            self._save()
            return entry

    def update(self, server_id: str, data: ServerEntryIn) -> ServerEntry:
        with self._lock:
            old = self._entries.get(server_id)
            if old is None:
                raise ServerNotFoundError(f"no saved server with id {server_id!r}")
            self._check_name(data.name, own_id=server_id)
            entry = old.model_copy(update=data.model_dump())
            self._entries[server_id] = entry
            self._save()
            return entry

    def delete(self, server_id: str) -> None:
        with self._lock:
            if self._entries.pop(server_id, None) is None:
                raise ServerNotFoundError(f"no saved server with id {server_id!r}")
            self._save()

    def touch_connected(self, server_id: str) -> ServerEntry:
        with self._lock:
            entry = self._entries.get(server_id)
            if entry is None:
                raise ServerNotFoundError(f"no saved server with id {server_id!r}")
            entry = entry.model_copy(update={"last_connected_at": time.time()})
            self._entries[server_id] = entry
            self._save()
            return entry
