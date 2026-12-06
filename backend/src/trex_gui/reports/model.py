"""Test recordings and their analysis (#31, D-028).

A recording holds what a test report needs: the setup at the start (server, ports, groups,
names, LLDP/CDP neighbors), one sample per second (port counters, pg_id and ASTF stats, port
link state), the server's events and the traffic actions taken in the GUI.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from ..adapter.models import (
    AstfStats,
    Event,
    PgidStats,
    PortInfo,
    ServerInfo,
    StatsSnapshot,
)
from ..servers import PortGroup
from ..timeref import TimeRefStatus


class Sample(BaseModel):
    t: float
    stats: StatsSnapshot
    ports: list[PortInfo] = Field(default_factory=list)
    pgids: PgidStats | None = None
    astf: AstfStats | None = None


class RecordedAction(BaseModel):
    """Something done to the server during the recording (load profile, start, stop...)."""

    t: float
    text: str
    details: dict[str, Any] = Field(default_factory=dict)


class Setup(BaseModel):
    """The test setup when the recording started."""

    server_name: str
    host: str
    sync_port: int
    username: str
    info: ServerInfo | None = None
    ports: list[PortInfo] = Field(default_factory=list)
    port_groups: list[PortGroup] = Field(default_factory=list)
    port_names: dict[int, str] = Field(default_factory=dict)


class Recording(BaseModel):
    id: str
    server_id: str
    title: str
    note: str = ""
    started_at: float
    stopped_at: float | None = None
    setup: Setup
    samples: list[Sample] = Field(default_factory=list)
    events: list[Event] = Field(default_factory=list)
    actions: list[RecordedAction] = Field(default_factory=list)
    # time reference measurements during the recording (#39): start, every minute, stop
    timeref: list[TimeRefStatus] = Field(default_factory=list)


# --- analysis results -------------------------------------------------------------------------
class Outage(BaseModel):
    """A stretch of seconds in which the receiving port got clearly less than was sent."""

    start: float
    end: float
    lost_packets: int
    tx_pps: float = Field(description="send rate during the outage")
    convergence_ms: float = Field(description="loss-derived: lost packets / send rate (RFC 6412)")

    @property
    def window_s(self) -> float:
        return self.end - self.start


class DirectionResult(BaseModel):
    """One sending port and the port it is cabled to (from the port groups)."""

    label: str  # "Ports 0↔1: 0 → 1"
    group: str
    tx_port: int
    rx_port: int
    tx_packets: int = 0
    rx_packets: int = 0
    lost_packets: int = 0
    loss_pct: float = 0.0
    avg_tx_pps: float = 0.0
    convergence_ms: float = Field(0.0, description="all lost packets / average send rate")
    outages: list[Outage] = Field(default_factory=list)


class PortResult(BaseModel):
    port: int
    name: str | None = None
    tx_packets: int = 0
    rx_packets: int = 0
    tx_bytes: int = 0
    rx_bytes: int = 0
    tx_errors: int = 0
    rx_errors: int = 0
    max_tx_pps: float = 0.0
    max_rx_pps: float = 0.0
    link_changes: list[tuple[float, bool]] = Field(
        default_factory=list, description="(time, link up?) when the link state changed"
    )


class StreamResult(BaseModel):
    """Per pg_id stream: exact loss from flow stats, latency and sequence errors."""

    pg_id: int
    tx_packets: int = 0
    rx_packets: int = 0
    lost_packets: int = 0
    settled: bool = Field(
        True,
        description="the stream had stopped sending at the end, "
        "so its counters are final (loss only then)",
    )
    tx_pps: float = 0.0
    convergence_ms: float | None = None
    latency_min_us: float | None = None
    latency_avg_us: float | None = None
    latency_max_us: float | None = None
    jitter_us: float | None = None
    dropped: int = 0
    out_of_order: int = 0
    duplicates: int = 0
    seq_too_high: int = 0
    seq_too_low: int = 0


class AstfResult(BaseModel):
    client_connects: int = 0
    server_connects: int = 0
    max_active_flows: float = 0.0
    max_cps: float = 0.0
    errors: dict[str, int] = Field(default_factory=dict)
    latency_max_us: float | None = None


class Analysis(BaseModel):
    duration_s: float
    samples: int
    directions: list[DirectionResult] = Field(default_factory=list)
    ports: list[PortResult] = Field(default_factory=list)
    streams: list[StreamResult] = Field(default_factory=list)
    astf: AstfResult | None = None
    total_lost: int = 0
    total_errors: int = 0
    longest_convergence_ms: float = 0.0
    max_latency_us: float | None = None
    counter_resets: int = 0


class ReportInfo(BaseModel):
    """A finished report in the list."""

    id: str
    server_id: str
    server_name: str
    title: str
    note: str = ""
    mode: str | None = None
    started_at: float
    stopped_at: float
    duration_s: float
    total_lost: int
    outages: int
    longest_convergence_ms: float
    max_latency_us: float | None = None
    total_errors: int = 0
    has_pdf: bool = True


class RecordingStatus(BaseModel):
    """A recording in progress."""

    id: str
    server_id: str
    title: str
    started_at: float
    samples: int
    events: int
    actions: int
