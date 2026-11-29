"""Typed DTOs exchanged between the adapter, the bridge and the UI."""

from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ConnectionConfig(BaseModel):
    host: str = "localhost"
    sync_port: int = Field(4501, ge=1, le=65535)
    async_port: int = Field(4500, ge=1, le=65535)
    username: str = "trex-gui"
    sync_timeout: float | None = Field(None, gt=0, description="seconds; None = client default")
    async_timeout: float | None = Field(None, gt=0, description="seconds; None = client default")


class ServerInfo(BaseModel):
    host: str
    version: str
    build_date: str | None = None
    mode: str = "STL"
    port_count: int
    core_type: str | None = None
    dp_core_count: int | None = None


class PortState(str, Enum):
    """Normalised from TRex's ``Port.STATES_MAP``."""

    IDLE = "idle"
    STREAMS = "streams"  # streams loaded, not transmitting
    TRANSMITTING = "transmitting"
    PAUSED = "paused"
    UNKNOWN = "unknown"


class PortInfo(BaseModel):
    port_id: int
    driver: str | None = None
    description: str | None = None
    speed_gbps: float | None = None
    link_up: bool | None = None
    owner: str | None = None
    acquired: bool = False  # acquired by *this* session
    state: PortState = PortState.UNKNOWN
    service_mode: bool = False
    src_mac: str | None = None
    src_ipv4: str | None = None
    stream_count: int = 0


class ProfileRequest(BaseModel):
    """Load a STL profile file (``.py``/``.yaml``/``.pcap``) onto ports via the client API."""

    path: str
    ports: list[int] = Field(min_length=1)
    tunables: dict[str, Any] = Field(default_factory=dict)


class StartRequest(BaseModel):
    ports: list[int] = Field(min_length=1)
    mult: str = Field("1", description='TRex multiplier, e.g. "1", "50%", "10kpps", "1gbps"')
    duration: float = Field(-1, description="seconds; -1 = run until stopped")
    force: bool = False


class PortStats(BaseModel):
    port_id: int | None = None  # None for the "total" row
    opackets: int = 0
    ipackets: int = 0
    obytes: int = 0
    ibytes: int = 0
    oerrors: int = 0
    ierrors: int = 0
    tx_pps: float = 0.0
    rx_pps: float = 0.0
    tx_bps: float = 0.0
    rx_bps: float = 0.0
    tx_bps_l1: float = 0.0
    rx_bps_l1: float = 0.0
    tx_util: float = 0.0
    rx_util: float = 0.0


class GlobalStats(BaseModel):
    cpu_util: float = 0.0
    rx_cpu_util: float = 0.0
    tx_pps: float = 0.0
    rx_pps: float = 0.0
    tx_bps: float = 0.0
    rx_bps: float = 0.0
    rx_drop_bps: float = 0.0
    queue_full: int = 0


class StatsSnapshot(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    timestamp: float
    global_: GlobalStats = Field(alias="global")
    ports: dict[int, PortStats]
    total: PortStats


class EventSeverity(str, Enum):
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"


class Event(BaseModel):
    timestamp: float
    severity: EventSeverity = EventSeverity.INFO
    source: str = "server"
    message: str
