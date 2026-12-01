"""In-memory TRex simulator for tests, UI development and demo mode (no server needed).

It mimics the STL client semantics the GUI relies on:
- ports must be acquired before traffic commands; ports owned by others need ``force``
- state machine: idle -> streams (profile loaded) -> transmitting <-> paused -> streams
- ports are looped back in pairs (0<->1, 2<->3, ...) so TX on one port shows as RX on its peer
- counters advance with an injectable clock, so tests are deterministic
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from .. import discovery
from .base import TrexAdapter
from .errors import (
    ConnectionFailedError,
    InvalidProfileError,
    InvalidStateError,
    NotConnectedError,
    PortNotAcquiredError,
    PortOwnedError,
)
from .models import (
    ConnectionConfig,
    DiscoveryIdentity,
    Event,
    EventSeverity,
    FlowStats,
    GlobalStats,
    LatencyStats,
    NeighborInfo,
    PgidStats,
    PortInfo,
    PortState,
    PortStats,
    ProfileRequest,
    ServerInfo,
    StartRequest,
    StatsSnapshot,
)

PKT_SIZE = 64  # bytes (L2, without FCS overhead modelling)
L1_OVERHEAD = 20  # preamble + IFG
BASE_PPS = 1000.0  # rate of a profile at mult "1"
PROFILE_SUFFIXES = (".py", ".yaml", ".yml", ".pcap", ".cap")

_MULT_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*(%|[kmg]?pps|[kmg]?bps)?\s*$", re.IGNORECASE)
_SCALE = {"": 1.0, "k": 1e3, "m": 1e6, "g": 1e9}


def parse_mult(mult: str, speed_gbps: float) -> float:
    """Convert a TRex multiplier string into packets per second (simplified model)."""
    m = _MULT_RE.match(mult)
    if not m:
        raise InvalidStateError(f"invalid multiplier {mult!r}")
    value = float(m.group(1))
    unit = (m.group(2) or "").lower()
    line_rate_pps = speed_gbps * 1e9 / ((PKT_SIZE + L1_OVERHEAD) * 8)
    if unit == "":
        return BASE_PPS * value
    if unit == "%":
        return line_rate_pps * value / 100.0
    if unit.endswith("pps"):
        return value * _SCALE[unit[:-3]]
    return value * _SCALE[unit[:-3]] / ((PKT_SIZE + L1_OVERHEAD) * 8)  # bps -> L1 pps


@dataclass
class _Port:
    port_id: int
    speed_gbps: float = 10.0
    owner: str | None = None
    state: PortState = PortState.IDLE
    service_mode: bool = False
    stream_count: int = 0
    pgids: bool = False  # profile carries flow (pg_id 7) + latency (pg_id 8) streams
    direction: int | None = None  # last profile direction loaded (#21)
    mult: str = "1"
    tx_pps: float = 0.0
    stop_at: float | None = None
    counters: dict[str, float] = field(default_factory=lambda: {"opackets": 0.0, "ipackets": 0.0})


class FakeTrexAdapter(TrexAdapter):
    def __init__(
        self,
        port_count: int = 2,
        clock: Callable[[], float] = time.monotonic,
        foreign_owners: dict[int, str] | None = None,
        reachable: bool = True,
        version: str = "v3.08 (fake)",
    ) -> None:
        self._clock = clock
        self._port_count = port_count
        self._foreign = dict(foreign_owners or {})
        self._reachable = reachable
        self._version = version
        self._config: ConnectionConfig | None = None
        self._ports: dict[int, _Port] = {}
        self._disc_wanted: set[int] = set()
        self._disc_identity = DiscoveryIdentity()
        self._disc_since: dict[int, float] = {}
        self._events: list[Event] = []
        self._last_tick = clock()

    # --- helpers ----------------------------------------------------------------------
    def _require_connected(self) -> ConnectionConfig:
        if self._config is None:
            raise NotConnectedError("not connected to a TRex server")
        return self._config

    def _user(self) -> str:
        return self._require_connected().username

    def _port(self, port_id: int) -> _Port:
        self._require_connected()
        try:
            return self._ports[port_id]
        except KeyError:
            raise InvalidStateError(f"port {port_id} does not exist") from None

    def _owned(self, ports: Sequence[int]) -> list[_Port]:
        result = []
        for pid in ports:
            p = self._port(pid)
            if p.owner != self._user():
                raise PortNotAcquiredError(f"port {pid} is not acquired by this session")
            result.append(p)
        return result

    def _emit(self, message: str, severity: EventSeverity = EventSeverity.INFO) -> None:
        self._events.append(Event(timestamp=time.time(), severity=severity, message=message))

    def _advance(self) -> None:
        now = self._clock()
        for p in self._ports.values():
            if p.state is not PortState.TRANSMITTING:
                continue
            end = now if p.stop_at is None else min(now, p.stop_at)
            dt = max(0.0, end - self._last_tick)
            sent = p.tx_pps * dt
            p.counters["opackets"] += sent
            peer = self._ports.get(p.port_id ^ 1)
            if peer is not None:
                peer.counters["ipackets"] += sent
            if p.stop_at is not None and now >= p.stop_at:
                p.state, p.tx_pps, p.stop_at = PortState.STREAMS, 0.0, None
                self._emit(f"Port {p.port_id} job done")
        self._last_tick = now

    # --- connection -------------------------------------------------------------------
    def connect(self, config: ConnectionConfig) -> ServerInfo:
        if not self._reachable:
            raise ConnectionFailedError(
                f"cannot connect to {config.host}:{config.sync_port} (fake: unreachable)"
            )
        self._config = config
        self._ports = {i: _Port(i) for i in range(self._port_count)}
        for pid, owner in self._foreign.items():
            if pid in self._ports:
                self._ports[pid].owner = owner
        self._last_tick = self._clock()
        self._emit(f"connected to {config.host}")
        return self.get_server_info()

    def disconnect(self, stop_traffic: bool = True, release_ports: bool = True) -> None:
        if self._config is None:
            return
        mine = [p.port_id for p in self._ports.values() if p.owner == self._user()]
        if stop_traffic and mine:
            self.stop(mine)
        if release_ports and mine:
            self.release(mine)
        self._config = None

    def is_connected(self) -> bool:
        return self._config is not None

    def get_server_info(self) -> ServerInfo:
        cfg = self._require_connected()
        return ServerInfo(
            host=cfg.host,
            version=self._version,
            mode="STL",
            port_count=self._port_count,
            core_type="fake",
            dp_core_count=1,
        )

    # --- ports ------------------------------------------------------------------------
    def get_ports(self) -> list[PortInfo]:
        self._require_connected()
        self._advance()
        user = self._user()
        return [
            PortInfo(
                port_id=p.port_id,
                driver="net_fake",
                description="Simulated port",
                speed_gbps=p.speed_gbps,
                link_up=True,
                owner=p.owner,
                acquired=p.owner == user,
                state=p.state,
                service_mode=p.service_mode,
                src_mac=f"02:00:00:00:00:{p.port_id:02x}",
                src_ipv4=f"10.0.{p.port_id}.1",
                stream_count=p.stream_count,
                **self._discovery_fields(p.port_id),
            )
            for p in self._ports.values()
        ]

    def acquire(self, ports: Sequence[int], force: bool = False) -> None:
        user = self._user()
        for pid in ports:
            p = self._port(pid)
            if p.owner not in (None, user) and not force:
                raise PortOwnedError(f"port {pid} is owned by {p.owner!r}; use force to take it")
        for pid in ports:
            self._ports[pid].owner = user

    def release(self, ports: Sequence[int]) -> None:
        for p in self._owned(ports):
            if p.state in (PortState.TRANSMITTING, PortState.PAUSED):
                raise InvalidStateError(f"port {p.port_id} is transmitting; stop it first")
        for pid in ports:
            self._ports[pid].owner = None

    def reset(self, ports: Sequence[int]) -> None:
        self.acquire(ports, force=True)
        self.stop(ports)
        self.remove_all_streams(ports)
        self.clear_stats(ports)

    def set_service_mode(self, ports: Sequence[int], enabled: bool) -> None:
        for p in self._owned(ports):
            p.service_mode = enabled

    # --- traffic ----------------------------------------------------------------------
    def load_profile(self, request: ProfileRequest) -> None:
        if not request.path.lower().endswith(PROFILE_SUFFIXES):
            raise InvalidProfileError(
                f"unsupported profile type {request.path!r}; expected one of {PROFILE_SUFFIXES}"
            )
        for p in self._owned(request.ports):
            if p.state in (PortState.TRANSMITTING, PortState.PAUSED):
                raise InvalidStateError(f"port {p.port_id} is transmitting")
        for p in self._owned(request.ports):
            p.stream_count += 1
            p.direction = request.direction(p.port_id)
            p.pgids = p.pgids or "pgid" in request.path.lower()
            p.state = PortState.STREAMS

    def remove_all_streams(self, ports: Sequence[int]) -> None:
        for p in self._owned(ports):
            if p.state in (PortState.TRANSMITTING, PortState.PAUSED):
                raise InvalidStateError(f"port {p.port_id} is transmitting")
        for p in self._owned(ports):
            p.stream_count, p.state, p.pgids = 0, PortState.IDLE, False

    def start(self, request: StartRequest) -> None:
        self._advance()
        ports = self._owned(request.ports)
        for p in ports:
            if p.stream_count == 0:
                raise InvalidStateError(f"port {p.port_id} has no streams loaded")
            if p.state in (PortState.TRANSMITTING, PortState.PAUSED) and not request.force:
                raise InvalidStateError(f"port {p.port_id} is already active; use force")
        now = self._clock()
        for p in ports:
            p.mult = request.mult
            p.tx_pps = parse_mult(request.mult, p.speed_gbps) * p.stream_count
            p.state = PortState.TRANSMITTING
            p.stop_at = now + request.duration if request.duration > 0 else None
        self._emit(f"Port(s) {list(request.ports)} started (mult={request.mult})")

    def stop(self, ports: Sequence[int], force: bool = False) -> None:
        self._advance()
        taken = []
        if force:  # take over ports owned by others (or nobody), like the real adapter
            for pid in ports:
                p = self._port(pid)
                if p.owner != self._user():
                    p.owner = self._user()
                    taken.append(p)
        for p in self._owned(ports):
            if p.state in (PortState.TRANSMITTING, PortState.PAUSED):
                p.state, p.tx_pps, p.stop_at = PortState.STREAMS, 0.0, None
                self._emit(f"Port {p.port_id} stopped")
        for p in taken:
            p.owner = None

    def pause(self, ports: Sequence[int]) -> None:
        self._advance()
        owned = self._owned(ports)
        for p in owned:
            if p.state is not PortState.TRANSMITTING:
                raise InvalidStateError(f"port {p.port_id} is not transmitting")
        for p in owned:
            p.state = PortState.PAUSED

    def resume(self, ports: Sequence[int]) -> None:
        self._advance()
        owned = self._owned(ports)
        for p in owned:
            if p.state is not PortState.PAUSED:
                raise InvalidStateError(f"port {p.port_id} is not paused")
        for p in owned:
            p.state = PortState.TRANSMITTING

    def update(self, ports: Sequence[int], mult: str, force: bool = False) -> None:
        self._advance()
        owned = self._owned(ports)
        for p in owned:
            if p.state not in (PortState.TRANSMITTING, PortState.PAUSED):
                raise InvalidStateError(f"port {p.port_id} is not active")
        for p in owned:
            p.mult = mult
            p.tx_pps = parse_mult(mult, p.speed_gbps) * p.stream_count

    # --- telemetry --------------------------------------------------------------------
    def _port_stats(self, p: _Port) -> PortStats:
        active = p.state is PortState.TRANSMITTING
        tx_pps = p.tx_pps if active else 0.0
        peer = self._ports.get(p.port_id ^ 1)
        rx_pps = peer.tx_pps if peer and peer.state is PortState.TRANSMITTING else 0.0
        line_bps = p.speed_gbps * 1e9
        opk, ipk = int(p.counters["opackets"]), int(p.counters["ipackets"])
        tx_l1 = tx_pps * (PKT_SIZE + L1_OVERHEAD) * 8
        rx_l1 = rx_pps * (PKT_SIZE + L1_OVERHEAD) * 8
        return PortStats(
            port_id=p.port_id,
            opackets=opk,
            ipackets=ipk,
            obytes=opk * PKT_SIZE,
            ibytes=ipk * PKT_SIZE,
            tx_pps=tx_pps,
            rx_pps=rx_pps,
            tx_bps=tx_pps * PKT_SIZE * 8,
            rx_bps=rx_pps * PKT_SIZE * 8,
            tx_bps_l1=tx_l1,
            rx_bps_l1=rx_l1,
            tx_util=100.0 * tx_l1 / line_bps,
            rx_util=100.0 * rx_l1 / line_bps,
        )

    def get_stats(self, ports: Sequence[int] | None = None) -> StatsSnapshot:
        self._require_connected()
        self._advance()
        ids = list(self._ports) if ports is None else list(ports)
        per_port = {pid: self._port_stats(self._port(pid)) for pid in ids}
        numeric = [k for k in PortStats.model_fields if k not in ("port_id", "tx_util", "rx_util")]
        total = PortStats(**{k: sum(getattr(s, k) for s in per_port.values()) for k in numeric})
        any_tx = any(s.tx_pps for s in per_port.values())
        return StatsSnapshot(
            timestamp=time.time(),
            global_=GlobalStats(
                cpu_util=5.0 if any_tx else 0.0,
                tx_pps=total.tx_pps,
                rx_pps=total.rx_pps,
                tx_bps=total.tx_bps,
                rx_bps=total.rx_bps,
            ),
            ports=per_port,
            total=total,
        )

    def clear_stats(self, ports: Sequence[int] | None = None) -> None:
        self._require_connected()
        self._advance()
        for pid in list(self._ports) if ports is None else ports:
            self._port(pid).counters = {"opackets": 0.0, "ipackets": 0.0}

    def pop_events(self) -> list[Event]:
        events, self._events = self._events, []
        return events

    def get_pgid_stats(self) -> PgidStats:
        """Simulated pg_id stats for profiles whose path contains "pgid": each such port
        sends two equal streams, pg_id 7 (flow stats) and pg_id 8 (latency)."""
        self._require_connected()
        self._advance()
        ports = [p for p in self._ports.values() if p.pgids and p.stream_count]
        if not ports:
            return PgidStats(timestamp=time.time())
        tx = sum(p.counters["opackets"] for p in ports) / 2
        pps = sum(p.tx_pps for p in ports if p.state is PortState.TRANSMITTING) / 2
        rx_ratio = 1.0 if all(p.port_id ^ 1 in self._ports for p in ports) else 0.0

        def flow(pg: int) -> FlowStats:
            return FlowStats(
                pg_id=pg,
                tx_pkts=int(tx),
                rx_pkts=int(tx * rx_ratio),
                tx_bytes=int(tx) * PKT_SIZE,
                rx_bytes=int(tx * rx_ratio) * PKT_SIZE,
                tx_pps=pps,
                rx_pps=pps * rx_ratio,
                tx_bps=pps * PKT_SIZE * 8,
                rx_bps=pps * rx_ratio * PKT_SIZE * 8,
                tx_bps_l1=pps * (PKT_SIZE + L1_OVERHEAD) * 8,
                rx_bps_l1=pps * rx_ratio * (PKT_SIZE + L1_OVERHEAD) * 8,
            )

        rx = int(tx * rx_ratio)
        latency = LatencyStats(
            pg_id=8,
            average=12.5 if rx else 0.0,
            jitter=1.5 if rx else 0.0,
            total_min=8.0 if rx else 0.0,
            total_max=40.0 if rx else 0.0,
            last_max=20.0 if rx else 0.0,
            histogram={10: rx * 9 // 10, 20: rx - rx * 9 // 10} if rx else {},
        )
        return PgidStats(timestamp=time.time(), flow=[flow(7), flow(8)], latency=[latency])

    # --- test/demo helper -----------------------------------------------------------------
    def simulate_foreign_traffic(
        self, port_id: int, owner: str = "console", mult: str = "1"
    ) -> None:
        """Make a port look like another user (e.g. the TRex console) is transmitting on it."""
        self._advance()
        p = self._port(port_id)
        p.owner, p.stream_count = owner, max(1, p.stream_count)
        p.mult, p.tx_pps = mult, parse_mult(mult, p.speed_gbps) * p.stream_count
        p.state, p.stop_at = PortState.TRANSMITTING, None

    # --- LLDP/CDP (#26): ports 2n <-> 2n+1 are looped, so a port sees its peer ------------
    def sync_discovery(self, ports: Sequence[int], identity: DiscoveryIdentity) -> None:
        self._require_connected()
        self._disc_wanted = {p for p in ports if p in self._ports}
        self._disc_identity = identity
        for pid in list(self._disc_since):
            if not self._disc_active(pid):
                del self._disc_since[pid]
        for pid in self._disc_wanted:
            if self._disc_active(pid):
                self._disc_since.setdefault(pid, time.time())

    def _disc_active(self, pid: int) -> bool:
        p = self._ports.get(pid)
        return p is not None and pid in self._disc_wanted and p.owner == self._user()

    def _discovery_fields(self, pid: int) -> dict[str, Any]:
        active = self._disc_active(pid)
        note = None
        if pid in self._disc_wanted and not active:
            note = "acquire the port to run discovery"
        neighbors: list[NeighborInfo] = []
        peer = pid ^ 1
        if active and self._disc_active(peer):
            i = self._disc_identity
            frames = discovery.advertisement(
                f"02:00:00:00:00:{peer:02x}",
                peer,
                i.port_names.get(peer),
                i.system_name,
                i.system_description,
                "TRex v3.08",
            )
            seen = max(self._disc_since.get(pid, 0), self._disc_since.get(peer, 0))
            for f in frames:
                n = discovery.parse_frame(f)
                if n is not None:
                    neighbors.append(NeighborInfo(**vars(n), last_seen=seen))
        return {
            "discovery": pid in self._disc_wanted,
            "discovery_active": active,
            "discovery_note": note,
            "neighbors": neighbors,
        }
