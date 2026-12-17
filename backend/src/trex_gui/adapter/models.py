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


class NeighborInfo(BaseModel):
    """A device seen on a port via LLDP or CDP (#26)."""

    protocol: str = Field(description='"LLDP" or "CDP"')
    chassis_id: str | None = None
    port_id: str | None = None
    port_description: str | None = None
    system_name: str | None = None
    system_description: str | None = None
    platform: str | None = None
    management_address: str | None = None
    capabilities: list[str] = Field(default_factory=list)
    ttl: int | None = None
    last_seen: float = Field(description="unix time of the last frame from this neighbor")


class DiscoveryIdentity(BaseModel):
    """How our ports introduce themselves in LLDP/CDP (#26)."""

    system_name: str = "TRex"
    system_description: str = "TRex traffic generator (TRex GUI)"
    port_names: dict[int, str] = Field(default_factory=dict)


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
    # LLDP/CDP (#26): switched on for this port / actually running / why not / neighbors
    discovery: bool = False
    discovery_available: bool = True  # False: not possible on this port (#52)
    discovery_active: bool = False
    discovery_note: str | None = None
    discovery_hint: str | None = None  # how to make discovery work, for a tooltip (#52)
    neighbors: list[NeighborInfo] = Field(default_factory=list)


class ProfileRequest(BaseModel):
    """Load a STL profile file (``.py``/``.yaml``/``.pcap``) onto ports via the client API."""

    path: str
    ports: list[int] = Field(min_length=1)
    tunables: dict[str, Any] = Field(default_factory=dict)
    # profile "direction" per port (0 = forward, 1 = reverse; profiles use it to swap
    # source/destination). Missing ports use the TRex console rule: port_id % 2 (#21).
    directions: dict[int, int] | None = None

    def direction(self, port: int) -> int:
        if self.directions and port in self.directions:
            return 1 if self.directions[port] else 0
        return port % 2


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
    source: str = "server"  # server | local (TRex client) | bridge | api
    message: str
    seq: int = 0  # assigned by the bridge; unique per bridge process
    server: str | None = None  # server database id the event belongs to (#18); None = bridge


class FlowStats(BaseModel):
    """Per packet-group-id (pg_id) flow statistics, totals over all ports (#9)."""

    pg_id: int
    tx_pkts: int = 0
    rx_pkts: int = 0
    tx_bytes: int = 0
    rx_bytes: int = 0
    tx_pps: float = 0.0
    rx_pps: float = 0.0
    tx_bps: float = 0.0
    rx_bps: float = 0.0
    tx_bps_l1: float = 0.0
    rx_bps_l1: float = 0.0


class LatencyStats(BaseModel):
    """Per pg_id latency statistics. Times are in microseconds (#9)."""

    pg_id: int
    average: float = 0.0
    jitter: float = 0.0
    total_min: float = 0.0
    total_max: float = 0.0
    last_max: float = 0.0
    dropped: int = 0
    out_of_order: int = 0
    dup: int = 0
    seq_too_high: int = 0
    seq_too_low: int = 0
    histogram: dict[int, int] = Field(
        default_factory=dict, description="bucket lower bound (usec) -> packet count"
    )


class PgidStats(BaseModel):
    timestamp: float
    flow: list[FlowStats] = Field(default_factory=list)
    latency: list[LatencyStats] = Field(default_factory=list)
    flow_rx_err: int = 0
    flow_tx_err: int = 0
    latency_old_flow: int = 0
    latency_bad_hdr: int = 0


# --- ASTF (#8) ------------------------------------------------------------------------------
class AstfStartRequest(BaseModel):
    """Start the loaded ASTF profile on all ports (client side: even ports, server: odd)."""

    mult: float = Field(1.0, gt=0, description="multiplier of the profile's connections/s")
    duration: float = Field(-1, description="seconds; -1 = until stopped")
    nc: bool = Field(False, description="no close: don't wait for flows to end at stop")
    latency_pps: int = Field(0, ge=0, le=1_000_000, description="latency packets/s; 0 = off")
    ipv6: bool = False


class AstfSide(BaseModel):
    """Flow counters of one side (client or server), TCP and UDP added up."""

    active_flows: float = 0
    established_flows: float = 0
    connects: int = 0  # client: connections opened; server: connections accepted
    closed: int = 0
    tx_bytes: int = 0
    rx_bytes: int = 0
    tx_l7_bps: float = 0
    rx_l7_bps: float = 0
    errors: dict[str, int] = Field(
        default_factory=dict, description="non-zero error/drop counters by TRex name"
    )


class AstfLatency(BaseModel):
    port: int
    tx_pkts: int = 0
    rx_pkts: int = 0
    min_usec: float = 0
    avg_usec: float = 0
    max_usec: float = 0
    jitter_usec: float = 0
    seq_errors: int = 0
    histogram: dict[int, int] = Field(default_factory=dict)


class AstfStats(BaseModel):
    timestamp: float
    profile_state: str = Field("idle", description="idle | loaded | transmitting | busy")
    cps: float = 0  # connections per second, as TRex measures it
    expected_cps: float = 0
    client: AstfSide = Field(default_factory=AstfSide)
    server: AstfSide = Field(default_factory=AstfSide)
    latency: list[AstfLatency] = Field(default_factory=list)
