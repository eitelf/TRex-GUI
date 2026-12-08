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

from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

from .adapter.daemon import DaemonSettings
from .adapter.errors import (
    InvalidImportError,
    NameConflictError,
    PortGroupError,
    ServerNotFoundError,
)
from .adapter.models import ConnectionConfig

log = logging.getLogger("trex_gui.servers")
FILE_VERSION = 1


class PortGroup(BaseModel):
    """Ports that test together (#21, #23): ``src[i]`` is paired with ``dst[i]`` (by order).
    The source ports send the profile's forward direction (0); with ``bidirectional`` the
    destination ports send the reverse direction (1) as well."""

    name: str = Field(min_length=1, max_length=64)
    src: list[int] = Field(min_length=1, max_length=64, description="source ports, in pair order")
    dst: list[int] = Field(
        min_length=1, max_length=64, description="destination ports; dst[i] pairs with src[i]"
    )
    bidirectional: bool = True

    @field_validator("src", "dst", mode="before")
    @classmethod
    def _one_port_is_a_list(cls, v: object) -> object:
        return [v] if isinstance(v, int) else v  # servers.json from #21 stored single ports

    @field_validator("src", "dst")
    @classmethod
    def _port_range(cls, v: list[int]) -> list[int]:
        for p in v:
            if not 0 <= p <= 255:
                raise ValueError(f"port {p} is out of range 0..255")
        return v

    @field_validator("name")
    @classmethod
    def _strip_name(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("must not be empty")
        return v

    @model_validator(mode="after")
    def _pairs(self) -> PortGroup:
        if len(self.src) != len(self.dst):
            raise ValueError(
                f"needs as many destination ports as source ports ({len(self.src)} source, "
                f"{len(self.dst)} destination)"
            )
        ports = self.src + self.dst
        if len(set(ports)) != len(ports):
            raise ValueError("a port can appear only once in a group")
        return self

    @property
    def pairs(self) -> list[tuple[int, int]]:
        return list(zip(self.src, self.dst, strict=True))

    @property
    def ports(self) -> list[int]:
        return self.src + self.dst


def default_port_groups(port_count: int) -> list[PortGroup]:
    """TRex's pairs: 0<->1, 2<->3, ... (an odd last port stays ungrouped)."""
    return [
        PortGroup(name=f"Ports {i}↔{i + 1}", src=[i], dst=[i + 1])
        for i in range(0, port_count - 1, 2)
    ]


def check_port_groups(groups: list[PortGroup], port_count: int | None) -> None:
    """Unique names, a port in at most one group, ports exist (when the count is known)."""
    names: set[str] = set()
    used: dict[int, str] = {}
    for g in groups:
        key = g.name.casefold()
        if key in names:
            raise PortGroupError(f"duplicate group name {g.name!r}")
        names.add(key)
        for port in g.ports:
            if port in used:
                raise PortGroupError(f"port {port} is already in group {used[port]!r}")
            if port_count is not None and port >= port_count:
                raise PortGroupError(
                    f"port {port} does not exist (the server has ports 0..{port_count - 1})"
                )
            used[port] = g.name


class PortSettings(BaseModel):
    """Per-port settings of a server (#25, #26), stored with its entry."""

    name: str | None = Field(None, max_length=64, description="manual port name")
    discovery: bool = Field(False, description="LLDP/CDP discovery and advertisement")

    @field_validator("name")
    @classmethod
    def _blank_is_none(cls, v: str | None) -> str | None:
        return (v.strip() or None) if v is not None else None

    def is_default(self) -> bool:
        return self.name is None and not self.discovery


class ServerEntryIn(BaseModel):
    """What the user defines for a server."""

    name: str = Field(min_length=1, max_length=64, description="human name, unique")
    host: str = Field(min_length=1, max_length=253)
    sync_port: int = Field(4501, ge=1, le=65535)
    async_port: int = Field(4500, ge=1, le=65535)
    username: str = Field("trex-gui", min_length=1, max_length=64)
    sync_timeout: float | None = Field(None, gt=0, le=600)
    # start/stop TRex through trex_daemon_server on the TRex host (#30); None = not managed
    daemon: DaemonSettings | None = None

    @field_validator("name", "host", "username")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("must not be empty")
        return v

    @model_validator(mode="after")
    def _config_ports(self) -> ServerEntryIn:
        """A GUI-made TRex config must open the ports this entry connects to (#41)."""
        if self.daemon is not None and self.daemon.trex_config is not None:
            self.daemon.trex_config.check_ports(self.sync_port, self.async_port)
        return self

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
    # user-defined port groups (#21); None = TRex's default pairs
    port_groups: list[PortGroup] | None = None
    # per-port name and LLDP/CDP switch (#25, #26); ports with defaults are left out
    port_settings: dict[int, PortSettings] = Field(default_factory=dict)

    def port_names(self) -> dict[int, str]:
        return {p: s.name for p, s in self.port_settings.items() if s.name}

    def discovery_ports(self) -> list[int]:
        return sorted(p for p, s in self.port_settings.items() if s.discovery)


EXPORT_FORMAT = "trex-gui-servers"


class ServerExport(ServerEntryIn):
    """One server in an exported list (#35): what the user set up, without the id and the
    timestamps of this GUI, so the file can be imported by another GUI."""

    port_groups: list[PortGroup] | None = None
    port_settings: dict[int, PortSettings] = Field(default_factory=dict)


class ImportResult(BaseModel):
    added: list[str] = Field(default_factory=list)
    updated: list[str] = Field(default_factory=list)


def parse_server_list(raw: object) -> list[ServerExport]:
    """Entries of an exported document (``{"format", "version", "servers": [...]}``) or of a
    bare list. Every entry is checked before anything changes; errors name the entry."""
    if isinstance(raw, dict):
        fmt = raw.get("format", EXPORT_FORMAT)
        if fmt != EXPORT_FORMAT:
            raise InvalidImportError(f"not a TRex GUI server list (format {fmt!r})")
        version = raw.get("version", FILE_VERSION)
        if not isinstance(version, int) or version > FILE_VERSION:
            raise InvalidImportError(
                f"server list version {version!r} is newer than this GUI understands "
                f"({FILE_VERSION})"
            )
        raw = raw.get("servers")
    if not isinstance(raw, list):
        raise InvalidImportError("expected a list of servers (or a document with 'servers:')")
    entries: list[ServerExport] = []
    seen: set[str] = set()
    for i, item in enumerate(raw, start=1):
        label = f"entry {i}" + (
            f" ({item.get('name')!r})" if isinstance(item, dict) and item.get("name") else ""
        )
        try:
            e = ServerExport.model_validate(item)
            if e.port_groups is not None:
                check_port_groups(e.port_groups, None)
        except ValidationError as err:
            first = err.errors()[0]
            where = ".".join(str(x) for x in first["loc"]) or "entry"
            raise InvalidImportError(f"{label}: {where}: {first['msg']}") from None
        except PortGroupError as err:
            raise InvalidImportError(f"{label}: {err.message}") from None
        key = e.name.casefold()
        if key in seen:
            raise InvalidImportError(f"{label}: the name {e.name!r} appears twice")
        seen.add(key)
        entries.append(e)
    return entries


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
            # validate again: model_copy(update=...) would keep nested models as dicts
            entry = ServerEntry.model_validate({**old.model_dump(), **data.model_dump()})
            self._entries[server_id] = entry
            self._save()
            return entry

    def delete(self, server_id: str) -> None:
        with self._lock:
            if self._entries.pop(server_id, None) is None:
                raise ServerNotFoundError(f"no saved server with id {server_id!r}")
            self._save()

    # --- import / export (#35) ---------------------------------------------------------------
    def export(self) -> dict[str, object]:
        return {
            "format": EXPORT_FORMAT,
            "version": FILE_VERSION,
            "servers": [
                ServerExport.model_validate(e.model_dump()).model_dump(mode="json")
                for e in self.list()
            ],
        }

    def import_entries(self, entries: list[ServerExport]) -> ImportResult:
        """Merge by name (case-insensitive): update the entry with that name, add the others.
        Nothing is deleted. Port groups and port settings change only when the file has them."""
        result = ImportResult()
        with self._lock:
            by_name = {e.name.casefold(): e for e in self._entries.values()}
            for item in entries:
                fields = item.model_dump(exclude_unset=True)
                old = by_name.get(item.name.casefold())
                if old is None:
                    entry = ServerEntry.model_validate(
                        {
                            "id": uuid.uuid4().hex[:12],
                            "created_at": time.time(),
                            **item.model_dump(),
                        }
                    )
                    result.added.append(entry.name)
                else:
                    base = ServerEntryIn.model_validate(
                        item.model_dump(include=set(ServerEntryIn.model_fields))
                    ).model_dump()
                    extra = {k: fields[k] for k in ("port_groups", "port_settings") if k in fields}
                    entry = ServerEntry.model_validate({**old.model_dump(), **base, **extra})
                    result.updated.append(entry.name)
                self._entries[entry.id] = entry
            self._save()
        return result

    def set_port_groups(
        self, server_id: str, groups: list[PortGroup] | None, port_count: int | None
    ) -> ServerEntry:
        """Store the server's port groups (None = back to TRex's default pairs)."""
        if groups is not None:
            check_port_groups(groups, port_count)
        with self._lock:
            entry = self._entries.get(server_id)
            if entry is None:
                raise ServerNotFoundError(f"no saved server with id {server_id!r}")
            entry = entry.model_copy(update={"port_groups": groups})
            self._entries[server_id] = entry
            self._save()
            return entry

    def set_port_settings(
        self, server_id: str, port: int, changes: dict[str, object], port_count: int | None
    ) -> ServerEntry:
        """Change one port's settings (only the given fields)."""
        if port < 0 or (port_count is not None and port >= port_count):
            raise PortGroupError(
                f"port {port} does not exist"
                + (f" (the server has ports 0..{port_count - 1})" if port_count else "")
            )
        with self._lock:
            entry = self._entries.get(server_id)
            if entry is None:
                raise ServerNotFoundError(f"no saved server with id {server_id!r}")
            current = entry.port_settings.get(port, PortSettings())
            updated = PortSettings.model_validate({**current.model_dump(), **changes})
            settings = dict(entry.port_settings)
            if updated.is_default():
                settings.pop(port, None)
            else:
                settings[port] = updated
            entry = entry.model_copy(update={"port_settings": settings})
            self._entries[server_id] = entry
            self._save()
            return entry

    def touch_connected(self, server_id: str) -> ServerEntry:
        with self._lock:
            entry = self._entries.get(server_id)
            if entry is None:
                raise ServerNotFoundError(f"no saved server with id {server_id!r}")
            entry = entry.model_copy(update={"last_connected_at": time.time()})
            self._entries[server_id] = entry
            self._save()
            return entry
