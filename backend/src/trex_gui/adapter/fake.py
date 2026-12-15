"""In-memory TRex simulator for tests, UI development and demo mode (no server needed).

It mimics the STL client semantics the GUI relies on:
- ports must be acquired before traffic commands; ports owned by others need ``force``
- state machine: idle -> streams (profile loaded) -> transmitting <-> paused -> streams
- ports are looped back in pairs (0<->1, 2<->3, ...) so TX on one port shows as RX on its peer
- counters advance with an injectable clock, so tests are deterministic
"""

from __future__ import annotations

import json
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
    ServerModeError,
)
from .models import (
    AstfLatency,
    AstfSide,
    AstfStartRequest,
    AstfStats,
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
        # timestamps: wall time normally; the injected clock in tests (#31)
        self._wall: Callable[[], float] = time.time if clock is time.monotonic else clock
        self._port_count = port_count
        self._foreign = dict(foreign_owners or {})
        self._reachable = reachable
        self._version = version
        self._config: ConnectionConfig | None = None
        self._ports: dict[int, _Port] = {}
        self._ipv4: dict[int, tuple[str, str]] = {}  # L3 mode (#50): port -> (src, dst)
        self._disc_wanted: set[int] = set()
        self._disc_identity = DiscoveryIdentity()
        self._disc_since: dict[int, float] = {}
        self._events: list[Event] = []
        self.cleared: list[tuple[list[int] | None, bool]] = []  # clear_stats calls (tests)
        self._last_tick = clock()
        # simulated cable pulls (#31): port -> [start, end, down reported, up reported]
        self._link_down: dict[int, list] = {}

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
        self._events.append(Event(timestamp=self._wall(), severity=severity, message=message))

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
                # frames sent while the link of either end is down are lost (#31)
                down = self._down_time(p.port_id, self._last_tick, end)
                down = max(down, self._down_time(peer.port_id, self._last_tick, end))
                peer.counters["ipackets"] += sent * (1 - down / dt) if dt else 0
            if p.stop_at is not None and now >= p.stop_at:
                p.state, p.tx_pps, p.stop_at = PortState.STREAMS, 0.0, None
                self._emit(f"Port {p.port_id} job done")
        for pid, w in self._link_down.items():
            if not w[2] and now >= w[0]:
                w[2] = True
                self._emit(f"Link Down on port {pid}", EventSeverity.WARNING)
            if not w[3] and now >= w[1]:
                w[3] = True
                self._emit(f"Link Up on port {pid}")
        self._last_tick = now

    # --- connection -------------------------------------------------------------------
    def connect(self, config: ConnectionConfig) -> ServerInfo:
        running = fake_trex_mode(config.host)
        if running is None:  # stopped through the simulated daemon (#30)
            raise ConnectionFailedError(
                f"cannot connect to {config.host}:{config.sync_port}: connection refused "
                "(TRex is not running)"
            )
        if self.mode != running:
            # like a real server of the other mode answers (#8)
            raise ServerModeError(f"the server runs TRex in {running} mode", running)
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
            mode=self.mode,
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
                driver="net_af_packet",  # like Linux interface ports (#50)
                description="Simulated port",
                speed_gbps=p.speed_gbps,
                link_up=not self._is_down(p.port_id),
                owner=p.owner,
                acquired=p.owner == user,
                state=p.state,
                service_mode=p.service_mode,
                src_mac=f"02:00:00:00:00:{p.port_id:02x}",
                src_ipv4=self._ipv4.get(p.port_id, (f"10.0.{p.port_id}.1", ""))[0],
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

    def set_port_ipv4(self, port: int, src_ipv4: str, dst_ipv4: str) -> None:
        for p in self._owned([port]):
            if p.state in (PortState.TRANSMITTING, PortState.PAUSED):
                raise InvalidStateError(f"port {p.port_id} is transmitting")
            self._ipv4[p.port_id] = (src_ipv4, dst_ipv4)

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
            timestamp=self._wall(),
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

    def clear_stats(self, ports: Sequence[int] | None = None, pgids: bool = True) -> None:
        self._require_connected()
        self._advance()
        for pid in list(self._ports) if ports is None else ports:
            self._port(pid).counters = {"opackets": 0.0, "ipackets": 0.0}
        self.cleared.append((None if ports is None else list(ports), pgids))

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

    # --- simulated cable pull (#31) ------------------------------------------------------
    def simulate_link_down(self, port: int, after: float, duration: float) -> None:
        """Take a port's link down ``after`` seconds from now for ``duration`` seconds:
        frames to and from it are lost and Link Down/Up events appear."""
        start = self._clock() + after
        self._link_down[port] = [start, start + duration, False, False]

    def _down_time(self, port: int, a: float, b: float) -> float:
        w = self._link_down.get(port)
        if w is None or b <= a:
            return 0.0
        return max(0.0, min(b, w[1]) - max(a, w[0]))

    def _is_down(self, port: int) -> bool:
        w = self._link_down.get(port)
        return w is not None and w[0] <= self._clock() < w[1]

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


class FakeAstfAdapter(FakeTrexAdapter):
    """Simulated ASTF server (#8): whole-server ownership and profile, client side on the even
    ports and server side on the odd ones, flow counters that grow with the multiplier."""

    mode = "ASTF"
    CPS_PER_MULT = 100.0  # connections/s at multiplier 1
    PKTS_PER_FLOW = 10.0
    FLOW_SECONDS = 0.5  # how long a simulated flow stays open

    def __init__(self, **kw: Any) -> None:
        super().__init__(**kw)
        self._astf_mult = 0.0
        self._astf_started: float | None = None
        self._astf_flows = 0.0  # flows opened before the current run segment
        self._latency_pps = 0
        self._profile: str | None = None

    def _all(self) -> list[int]:
        return list(self._ports)

    def acquire(self, ports: Sequence[int], force: bool = False) -> None:
        super().acquire(self._all(), force=force)

    def release(self, ports: Sequence[int]) -> None:
        super().release(self._all())

    def reset(self, ports: Sequence[int]) -> None:
        super().reset(self._all())
        self._profile, self._astf_mult, self._astf_started = None, 0.0, None

    def load_profile(self, request: ProfileRequest) -> None:
        if not request.path.lower().endswith(".py"):
            raise InvalidProfileError(f"{request.path}: ASTF profiles are Python files")
        if self._astf_started is not None:
            raise InvalidStateError("traffic is running; stop it first")
        for port in self._owned(self._all()):
            port.stream_count, port.state = 1, PortState.STREAMS
        self._profile = request.path

    def remove_all_streams(self, ports: Sequence[int]) -> None:
        if self._astf_started is not None:
            raise InvalidStateError("traffic is running; stop it first")
        for port in self._owned(self._all()):
            port.stream_count, port.state = 0, PortState.IDLE
        self._profile = None

    def _opened(self, now: float) -> float:
        if self._astf_started is None:
            return self._astf_flows
        return self._astf_flows + self.CPS_PER_MULT * self._astf_mult * (now - self._astf_started)

    def start_astf(self, request: AstfStartRequest) -> None:
        self._owned(self._all())
        if self._profile is None:
            raise InvalidStateError("no ASTF profile loaded")
        if self._astf_started is not None:
            raise InvalidStateError("traffic is already running")
        self._astf_mult, self._astf_started = request.mult, self._clock()
        self._astf_flows += 1  # the first connection opens at once (deterministic tests)
        self._latency_pps = request.latency_pps
        cps = self.CPS_PER_MULT * request.mult
        for port in self._ports.values():
            port.state, port.tx_pps = PortState.TRANSMITTING, cps * self.PKTS_PER_FLOW / 2
            port.stop_at = self._clock() + request.duration if request.duration > 0 else None
        self._emit(f"ASTF traffic started (mult={request.mult:g})")

    def clear_stats(self, ports: Sequence[int] | None = None, pgids: bool = True) -> None:
        super().clear_stats(None, pgids)
        if self._astf_started is not None:  # the flow counters start again from now
            self._astf_started = self._clock()
        self._astf_flows = 0.0

    def start(self, request: StartRequest) -> None:
        try:
            mult = float(request.mult)
        except ValueError:
            raise InvalidStateError("ASTF needs a number as multiplier") from None
        self.start_astf(AstfStartRequest(mult=mult, duration=request.duration))

    def stop(self, ports: Sequence[int], force: bool = False) -> None:
        super().stop(self._all(), force=force)
        now = self._clock()
        self._astf_flows = self._opened(now)
        self._astf_started, self._astf_mult = None, 0.0

    def pause(self, ports: Sequence[int]) -> None:
        raise InvalidStateError("ASTF traffic can't be paused; stop it or change the rate")

    def resume(self, ports: Sequence[int]) -> None:
        raise InvalidStateError("ASTF traffic can't be paused; stop it or change the rate")

    def update(self, ports: Sequence[int], mult: str, force: bool = False) -> None:
        self._owned(self._all())
        try:
            value = float(mult)
        except ValueError:
            raise InvalidStateError(
                f"ASTF needs a number as multiplier (connections/s factor), got {mult!r}"
            ) from None
        if self._astf_started is None:
            raise InvalidStateError("no ASTF traffic is running")
        now = self._clock()
        self._astf_flows, self._astf_started, self._astf_mult = self._opened(now), now, value
        for port in self._ports.values():
            port.tx_pps = self.CPS_PER_MULT * value * self.PKTS_PER_FLOW / 2

    def get_astf_stats(self) -> AstfStats:
        self._require_connected()
        self._advance()
        if self._astf_started is not None and all(
            p.state is not PortState.TRANSMITTING for p in self._ports.values()
        ):  # duration elapsed
            self._astf_flows, self._astf_started = self._opened(self._clock()), None
        now = self._clock()
        opened = int(self._opened(now))
        running = self._astf_started is not None
        cps = self.CPS_PER_MULT * self._astf_mult if running else 0.0
        active = cps * self.FLOW_SECONDS
        closed = max(0, opened - int(active))

        def side(tx: int, rx: int) -> AstfSide:
            return AstfSide(
                active_flows=active,
                established_flows=active,
                connects=opened,
                closed=closed,
                tx_bytes=tx,
                rx_bytes=rx,
                tx_l7_bps=cps * tx / max(opened, 1) * 8,
                rx_l7_bps=cps * rx / max(opened, 1) * 8,
            )

        latency = (
            [
                AstfLatency(
                    port=pid,
                    tx_pkts=int(self._latency_pps),
                    rx_pkts=int(self._latency_pps),
                    min_usec=10,
                    avg_usec=40,
                    max_usec=90,
                    jitter_usec=5,
                )
                for pid in self._ports
            ]
            if running and self._latency_pps
            else []
        )
        state = "transmitting" if running else ("loaded" if self._profile else "idle")
        return AstfStats(
            timestamp=time.time(),
            profile_state=state,
            cps=cps,
            expected_cps=cps,
            client=side(opened * 300, opened * 30_000),
            server=side(opened * 30_000, opened * 300),
            latency=latency,
        )


# --- simulated TRex daemon (#30) ----------------------------------------------------------
#: TRex per simulated host: "STL" / "ASTF" while running, None when stopped. Hosts not
#: listed run TRex in the mode their name suggests ("astf" in the name -> ASTF).
FAKE_TREX: dict[str, str | None] = {}
# host -> the platform config (YAML) the last simulated start used (#41)
FAKE_STARTED_CFG: dict[str, str] = {}
FAKE_STARTED_SOURCE: dict[str, str] = {}  # host -> gui / host: the config of the start (#51)

FAKE_HOST_CFG = """\
- version: 2
  interfaces: ['03:00.0', '03:00.1']
  port_info:
    - {ip: 1.1.1.1, default_gw: 2.2.2.2}
    - {ip: 2.2.2.2, default_gw: 1.1.1.1}
"""

FAKE_DEVICES = {
    "0000:01:00.0": {
        "Slot": "0000:01:00.0", "Interface": "eno1", "Driver_str": "igb", "Active": "*Active*",
        "Vendor_str": "Intel Corporation", "Device_str": "I350 Gigabit Network Connection",
        "MAC": "52:54:00:00:01:00", "NUMA": 0,
    },
    "0000:03:00.0": {
        "Slot": "0000:03:00.0", "Interface": "ens3f0", "Driver_str": "i40e", "Active": "",
        "Vendor_str": "Intel Corporation", "Device_str": "Ethernet Controller X710 for 10GbE SFP+",
        "MAC": "52:54:00:00:03:00", "NUMA": 0,
    },
    "0000:03:00.1": {
        "Slot": "0000:03:00.1", "Interface": "ens3f1", "Driver_str": "i40e", "Active": "",
        "Vendor_str": "Intel Corporation", "Device_str": "Ethernet Controller X710 for 10GbE SFP+",
        "MAC": "52:54:00:00:03:01", "NUMA": 0,
    },
    "0000:82:00.0": {
        "Slot": "0000:82:00.0", "Interface": "enp130s0f0", "Driver_str": "qlcnic", "Active": "",
        "Vendor_str": "QLogic Corp.", "Device_str": "ISP8324 1/10GbE Converged Network Controller",
        "MAC": "52:54:00:00:82:00", "NUMA": 1,
    },
}  # fmt: skip


def fake_trex_mode(host: str) -> str | None:
    if host in FAKE_TREX:
        return FAKE_TREX[host]
    return "ASTF" if "astf" in host.lower() else "STL"


def fake_host_netinfo(now: float | None = None) -> dict[str, Any]:
    """The helper's JSON (#49, #50) for the simulated host: management by DHCP with an NTP
    server, test ports 0 and 1 as af_packet interfaces (MACs of the fake ports) with DHCP
    leases in one subnet, arp_ignore=0 (ARP flux warning)."""
    lease = {
        "server": "192.0.2.5",
        "routers": ["198.51.100.1"],
        "ntp_servers": [],
        "dns": ["192.0.2.5"],
        "lease_time": 14400,
    }
    return {
        "version": 1,
        "hostname": "demo-trex",
        "collected_at": time.time() if now is None else now,
        "interfaces": [
            {
                "name": "eth0",
                "mac": "52:54:00:12:34:56",
                "state": "UP",
                "ipv4": [
                    {"address": "192.0.2.20", "prefix": 24, "dynamic": True, "valid_lft": 80000}
                ],
                "gateway": "192.0.2.1",
                "dhcp": {**lease, "routers": ["192.0.2.1"], "ntp_servers": ["192.0.2.123"]},
                "arp_ignore": 0,
                "arp_announce": 0,
            },
            *(
                {
                    "name": f"enp1s0f{i}",
                    "mac": f"02:00:00:00:00:{i:02x}",
                    "state": "UP",
                    "ipv4": [
                        {
                            "address": f"198.51.100.{11 + i}",
                            "prefix": 24,
                            "dynamic": True,
                            "valid_lft": 14000,
                        }
                    ],
                    "gateway": "198.51.100.1",
                    "dhcp": lease,
                    "arp_ignore": 0,
                    "arp_announce": 0,
                }
                for i in (0, 1)
            ),
        ],
    }


class FakeDaemon:
    """Simulated trex_daemon_server for demo mode and tests. A host name containing
    "nodaemon" has no daemon; one containing "nocfg" has no platform config (#41)."""

    def __init__(self, host: str, settings: Any, user: str, **_: Any) -> None:
        self.host, self.settings, self.user = host, settings, user

    def _check(self) -> None:
        from .daemon import DaemonUnreachableError

        if "nodaemon" in self.host.lower():
            raise DaemonUnreachableError(
                f"no TRex daemon at {self.host}:{self.settings.port} (connection refused)"
            )

    def status(self) -> Any:
        from .daemon import DaemonStatus, DaemonUnreachableError

        try:
            self._check()
        except DaemonUnreachableError as e:
            return DaemonStatus(reachable=False, message=e.message)
        mode = fake_trex_mode(self.host)
        # #51: the config of the running TRex (unknown if it was not started by FakeDaemon)
        source = FAKE_STARTED_SOURCE.get(self.host) if mode else None
        used = None
        if source == "gui":
            from .trex_config import parse_yaml

            used = parse_yaml(FAKE_STARTED_CFG[self.host])
        return DaemonStatus(
            reachable=True,
            running=mode is not None,
            mode=mode,  # type: ignore[arg-type]
            state="Running" if mode else "Idle",
            message="TRex is Running" if mode else "TRex is Idle",
            version="v3.08",
            command=f"./t-rex-64 -i{' --astf' if mode == 'ASTF' else ''}" if mode else None,
            config=self._config_source(),
            running_config=source,  # type: ignore[arg-type]
            running_trex_config=used,
        )

    def _host_has_config(self) -> bool:
        return "nocfg" not in self.host.lower()

    def _config_source(self) -> str:
        if self.settings.trex_config is not None:
            return "gui"
        return "host" if self._host_has_config() else "missing"

    def start(self, mode: str, timeout: float = 120) -> None:
        from .daemon import DaemonError
        from .trex_config import TrexConfigMissingError, render_yaml

        self._check()
        if fake_trex_mode(self.host) is not None:
            raise DaemonError("TRex is already running; stop it first")
        if self.settings.trex_config is not None:
            FAKE_STARTED_CFG[self.host] = render_yaml(self.settings.trex_config)
            FAKE_STARTED_SOURCE[self.host] = "gui"
        elif self._host_has_config():
            FAKE_STARTED_CFG[self.host] = FAKE_HOST_CFG
            FAKE_STARTED_SOURCE[self.host] = "host"
        else:
            raise TrexConfigMissingError(
                f"no TRex config on {self.host} (/etc/trex_cfg.yaml does not exist); "
                "make one with the guided setup"
            )
        FAKE_TREX[self.host] = mode

    def stop(self) -> None:
        self._check()
        FAKE_TREX[self.host] = None

    def log(self) -> str:
        self._check()
        mode = fake_trex_mode(self.host)
        return f"Starting TRex v3.08 please wait ...\n(simulated {mode or 'stopped'})\n"

    def devices(self) -> Any:
        from .trex_config import nics_from_devices

        self._check()
        return nics_from_devices(FAKE_DEVICES)

    def host_network(self) -> Any:
        """#50: a host whose name contains "nohostnet" has no helper data."""
        from ..hostnet import parse, unavailable

        self._check()
        if "nohostnet" in self.host.lower():
            return unavailable(
                "no host network data on the host (Can't get requested file "
                "/tmp/trex_files/host_netinfo.json). Install the helper trex-host-netinfo on "
                "the TRex host (wiki: Install TRex, step 7)."
            )
        return parse(json.dumps(fake_host_netinfo()))

    def host_config(self) -> Any:
        from .trex_config import HostTrexConfig, parse_yaml

        self._check()
        if not self._host_has_config():
            return HostTrexConfig(
                present=False,
                error="Can't get requested file /etc/trex_cfg.yaml: No such file or directory",
            )
        return HostTrexConfig(present=True, yaml=FAKE_HOST_CFG, config=parse_yaml(FAKE_HOST_CFG))
