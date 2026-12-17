"""Real adapter over the official TRex Stateless client (``trex.stl.api.STLClient``).

Only ``@client_api`` methods of the client are used, plus read-only getters of the ``Port``
objects returned by the ``get_port()`` client API (DECISIONS.md D-001).
"""

from __future__ import annotations

import contextlib
import functools
import logging
import os
import re
import socket
import time
from collections.abc import Callable, Mapping, Sequence
from typing import Any, TypeVar

from .. import discovery as lldp
from .base import TrexAdapter
from .errors import (
    ApiTimeoutError,
    ApiVersionMismatchError,
    ClientNotFoundError,
    ConnectionFailedError,
    InvalidProfileError,
    InvalidStateError,
    NotConnectedError,
    PortNotAcquiredError,
    PortOwnedError,
    ServerModeError,
    TrexGuiError,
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
from .trex_loader import TrexClientNotFoundError, load_stl_api

T = TypeVar("T")
log = logging.getLogger("trex_gui.adapter.stl")

# trex.common.trex_port.Port state constants (STATE_IDLE .. STATE_PCAP_TX)
_PORT_STATES = {
    0: PortState.IDLE,
    1: PortState.STREAMS,
    2: PortState.TRANSMITTING,
    3: PortState.PAUSED,
    4: PortState.TRANSMITTING,  # PCAP_TX
    5: PortState.STREAMS,  # ASTF_LOADED: profile loaded (#8)
    6: PortState.TRANSMITTING,  # ASTF_PARSE: starting
    7: PortState.TRANSMITTING,  # ASTF_BUILD: starting
    8: PortState.TRANSMITTING,  # ASTF_CLEANUP: stopping
}


# --- pure mapping helpers (unit-tested without a server) -------------------------------
def _num(d: Mapping[str, Any], key: str, default: float = 0) -> Any:
    v = d.get(key, default)
    return default if v is None else v


def map_port_stats(port_id: int | None, d: Mapping[str, Any]) -> PortStats:
    return PortStats(
        port_id=port_id,
        opackets=int(_num(d, "opackets")),
        ipackets=int(_num(d, "ipackets")),
        obytes=int(_num(d, "obytes")),
        ibytes=int(_num(d, "ibytes")),
        oerrors=int(_num(d, "oerrors")),
        ierrors=int(_num(d, "ierrors")),
        tx_pps=float(_num(d, "tx_pps")),
        rx_pps=float(_num(d, "rx_pps")),
        tx_bps=float(_num(d, "tx_bps")),
        rx_bps=float(_num(d, "rx_bps")),
        tx_bps_l1=float(_num(d, "tx_bps_L1")),
        rx_bps_l1=float(_num(d, "rx_bps_L1")),
        tx_util=float(_num(d, "tx_util")),
        rx_util=float(_num(d, "rx_util")),
    )


def map_global_stats(d: Mapping[str, Any]) -> GlobalStats:
    return GlobalStats(
        cpu_util=float(_num(d, "cpu_util")),
        rx_cpu_util=float(_num(d, "rx_cpu_util")),
        tx_pps=float(_num(d, "tx_pps")),
        rx_pps=float(_num(d, "rx_pps")),
        tx_bps=float(_num(d, "tx_bps")),
        rx_bps=float(_num(d, "rx_bps")),
        rx_drop_bps=float(_num(d, "rx_drop_bps")),
        queue_full=int(_num(d, "queue_full")),
    )


def map_stats(raw: Mapping[Any, Any], ports: Sequence[int]) -> StatsSnapshot:
    return StatsSnapshot(
        timestamp=time.time(),
        global_=map_global_stats(raw.get("global", {})),
        ports={pid: map_port_stats(pid, raw.get(pid, {})) for pid in ports},
        total=map_port_stats(None, raw.get("total", {})),
    )


def _total(v: Any) -> float:
    """pg_id flow values are per-port maps {0: x, 1: y, 'total': z} (TRex v3.08)."""
    if isinstance(v, Mapping):
        if "total" in v:
            return float(v["total"] or 0)
        return float(sum(x or 0 for x in v.values()))
    return float(v or 0)


def _pgid_items(d: Mapping[Any, Any]) -> list[tuple[int, Mapping[str, Any]]]:
    out = []
    for k, v in d.items():
        try:
            out.append((int(k), v))
        except (TypeError, ValueError):
            continue  # 'global' and friends
    return sorted(out)


def map_pgid_stats(raw: Mapping[str, Any]) -> PgidStats:
    flow_raw = raw.get("flow_stats") or {}
    lat_raw = raw.get("latency") or {}
    flow = [
        FlowStats(
            pg_id=pg,
            **{
                k: (int if k.endswith(("pkts", "bytes")) else float)(_total(d.get(k)))
                for k in FlowStats.model_fields
                if k != "pg_id"
            },
        )
        for pg, d in _pgid_items(flow_raw)
    ]
    latency = []
    for pg, d in _pgid_items(lat_raw):
        lat = d.get("latency") or {}
        err = d.get("err_cntrs") or {}
        hist = {int(float(b)): int(n) for b, n in (lat.get("histogram") or {}).items()}
        latency.append(
            LatencyStats(
                pg_id=pg,
                average=float(_num(lat, "average")),
                jitter=float(_num(lat, "jitter")),
                total_min=float(_num(lat, "total_min")),
                total_max=float(_num(lat, "total_max")),
                last_max=float(_num(lat, "last_max")),
                dropped=int(_num(err, "dropped")),
                out_of_order=int(_num(err, "out_of_order")),
                dup=int(_num(err, "dup")),
                seq_too_high=int(_num(err, "seq_too_high")),
                seq_too_low=int(_num(err, "seq_too_low")),
                histogram=dict(sorted(hist.items())),
            )
        )
    fg = flow_raw.get("global") or {}
    lg = lat_raw.get("global") or {}
    return PgidStats(
        timestamp=time.time(),
        flow=flow,
        latency=latency,
        flow_rx_err=int(_total(fg.get("rx_err"))),
        flow_tx_err=int(_total(fg.get("tx_err"))),
        latency_old_flow=int(_num(lg, "old_flow")),
        latency_bad_hdr=int(_num(lg, "bad_hdr")),
    )


def _opt_str(v: Any) -> str | None:
    if v is None:
        return None
    s = str(v).strip()
    return None if s in ("", "-", "N/A", "none") else s


def map_port_info(
    port_id: int,
    info: Mapping[str, Any],
    *,
    owner: str | None,
    acquired: bool,
    state: int | None,
    service_mode: bool,
    stream_count: int,
) -> PortInfo:
    link = info.get("link")
    speed = info.get("speed")
    return PortInfo(
        port_id=port_id,
        driver=_opt_str(info.get("driver")),
        description=_opt_str(info.get("description")),
        speed_gbps=float(speed) if isinstance(speed, int | float) else None,
        link_up=None if link not in ("UP", "DOWN") else link == "UP",
        owner=_opt_str(owner),
        acquired=acquired,
        state=_PORT_STATES.get(state, PortState.UNKNOWN)
        if state is not None
        else PortState.UNKNOWN,
        service_mode=service_mode,
        src_mac=_opt_str(info.get("src_mac")),
        src_ipv4=_opt_str(info.get("src_ipv4")),
        stream_count=stream_count,
    )


def event_time(ts: object, now: float) -> float:
    """When a TRex event happened (#38). The client keeps the receive time as local
    "YYYY-mm-dd HH:MM:SS" only; an event fetched later than that second is dated to the end
    of its second instead of the fetch time, so it lands in the right recording window."""
    try:
        second = time.mktime(time.strptime(str(ts), "%Y-%m-%d %H:%M:%S"))
    except (ValueError, OverflowError):
        return now
    if second > now:  # clock oddities: never in the future
        return now
    return min(now, second + 0.999)


def map_event(ev: Any) -> Event:
    ev_type = str(getattr(ev, "ev_type", "info")).lower()
    severity = (
        EventSeverity.ERROR
        if "err" in ev_type
        else EventSeverity.WARNING
        if "warn" in ev_type
        else EventSeverity.INFO
    )
    return Event(
        timestamp=event_time(getattr(ev, "ts", None), time.time()),
        severity=severity,
        source=str(getattr(ev, "origin", "server")),
        message=str(getattr(ev, "msg", ev)),
    )


def translate_error(exc: Exception) -> TrexGuiError:
    """Map a TRex client exception onto the GUI's typed errors (by class name and message,
    so this module does not need the TRex package at import time)."""
    msg = str(getattr(exc, "msg", None) or exc).strip()
    low = msg.lower()
    names = {c.__name__ for c in type(exc).__mro__}
    if "TRexTimeoutError" in names or "timeout" in low:
        return ApiTimeoutError(msg)
    if "mismatch between client and server versions" in low:
        return ApiVersionMismatchError(msg)
    if "failed to get server response" in low or "unable to connect" in low:
        return ConnectionFailedError(msg)
    if any(s in low for s in ("not owned", "not acquired", "acquired ports", "must be acquired")):
        return PortNotAcquiredError(msg)
    if "owned by" in low or "is already acquired" in low:
        return PortOwnedError(msg)
    if "profile" in low and ("load" in low or "file" in low or "not found" in low):
        return InvalidProfileError(msg)
    if "not connected" in low:
        return NotConnectedError(msg)
    return InvalidStateError(msg) if "state" in low else TrexGuiError(msg)


DEFAULT_PROBE_TIMEOUT = 5.0
MIN_PROBE_TIMEOUT = 5.0


def probe_tcp(host: str, port: int, timeout: float) -> None:
    """Check that the RPC port accepts TCP before handing over to ZMQ. ZMQ connects lazily,
    so without this a refused port and an unresponsive server would both look like a timeout
    (issue #5 asks for distinct messages). Plain socket check, not CLI scraping (D-001)."""
    where = f"{host}:{port}"
    # Windows retries SYNs to a closed port for ~2 s before reporting "refused"; a shorter
    # timeout would turn every refusal into a timeout there.
    timeout = max(timeout, MIN_PROBE_TIMEOUT)
    try:
        with socket.create_connection((host, port), timeout=timeout):
            pass
    except socket.gaierror as e:
        raise ConnectionFailedError(f"cannot resolve host {host!r}: {e.strerror or e}") from e
    except ConnectionRefusedError as e:
        raise ConnectionFailedError(
            f"connection refused by {where}: is TRex running in interactive mode (-i)?"
        ) from e
    except TimeoutError as e:  # socket.timeout is an alias of TimeoutError on 3.10+
        raise ApiTimeoutError(f"no response from {where} within {timeout:g} s") from e
    except OSError as e:  # unreachable network/host, etc.
        raise ConnectionFailedError(f"cannot reach {where}: {e.strerror or e}") from e


def _translated(fn: Callable[..., T]) -> Callable[..., T]:
    @functools.wraps(fn)
    def wrapper(self: STLAdapter, *args: Any, **kwargs: Any) -> T:
        try:
            return fn(self, *args, **kwargs)
        except TrexGuiError:
            raise
        except Exception as exc:  # TRexError and subclasses (and client-side bugs)
            if type(exc).__name__.startswith("TRex"):
                raise translate_error(exc) from exc
            raise

    return wrapper


class STLAdapter(TrexAdapter):
    def __init__(self, client_path: str | os.PathLike[str] | None = None) -> None:
        self._client_path = client_path
        self._client: Any = None
        self._api: Any = None
        self._config: ConnectionConfig | None = None
        self._disc = _DiscoveryState()
        #: TRex runs with --software (from the daemon); None: not known (#52)
        self._software_mode: bool | None = None

    # --- helpers ----------------------------------------------------------------------
    def _c(self) -> Any:
        if self._client is None or not self._client.is_connected():
            raise NotConnectedError("not connected to a TRex server")
        return self._client

    def _all_ports(self) -> list[int]:
        return list(range(self._c().get_port_count()))

    #: service mode is set per port (STL); ASTF sets it for the whole server (#29)
    service_mode_per_port = True

    # overridden by the ASTF adapter (#8)
    def _load_api(self) -> Any:
        return load_stl_api(self._client_path)

    def _new_client(self, api: Any, config: ConnectionConfig) -> Any:
        return api.STLClient(
            username=config.username,
            server=config.host,
            sync_port=config.sync_port,
            async_port=config.async_port,
            verbose_level="error",
            sync_timeout=config.sync_timeout,
            async_timeout=config.async_timeout,
        )

    # --- connection -------------------------------------------------------------------
    @_translated
    def connect(self, config: ConnectionConfig) -> ServerInfo:
        try:
            api = self._load_api()
        except TrexClientNotFoundError as e:
            raise ClientNotFoundError(str(e)) from e
        if self._client is not None and self._client.is_connected():
            self.disconnect()
        probe_tcp(config.host, config.sync_port, config.sync_timeout or DEFAULT_PROBE_TIMEOUT)
        client = self._new_client(api, config)
        try:
            client.connect()
        except Exception as exc:
            mode = _mode_mismatch(exc)
            if mode is not None:  # e.g. an ASTF server: the session retries with that adapter
                raise ServerModeError(f"the server runs TRex in {mode} mode", mode) from exc
            err = translate_error(exc)
            where = f"{config.host}:{config.sync_port}"
            if type(err) is ConnectionFailedError and "server response" in err.message.lower():
                # TCP port is open (probe passed) but the RPC server did not answer in time
                err = ApiTimeoutError(f"{where} accepted the connection but TRex did not answer")
            elif type(err) in (TrexGuiError, InvalidStateError):
                err = ConnectionFailedError(f"cannot connect to {where}: {err.message}")
            raise err from exc
        self._client, self._config, self._api = client, config, api
        self._disc = _DiscoveryState()
        return self.get_server_info()

    @_translated
    def disconnect(self, stop_traffic: bool = True, release_ports: bool = True) -> None:
        if self._client is None:
            return
        try:
            if self._client.is_connected():
                self._discovery_off(list(self._disc.active))
                self._client.disconnect(stop_traffic=stop_traffic, release_ports=release_ports)
        finally:
            self._client = None
            self._disc = _DiscoveryState()

    def is_connected(self) -> bool:
        return self._client is not None and bool(self._client.is_connected())

    @_translated
    def get_server_info(self) -> ServerInfo:
        c = self._c()
        ver = c.get_server_version() or {}
        sysinfo = c.get_server_system_info() or {}
        return ServerInfo(
            host=self._config.host if self._config else "",
            version=str(ver.get("version", "unknown")),
            build_date=_opt_str(ver.get("build_date")),
            mode=str(ver.get("mode", "STL")),
            port_count=int(sysinfo.get("port_count", c.get_port_count())),
            core_type=_opt_str(sysinfo.get("core_type")),
            dp_core_count=sysinfo.get("dp_core_count"),
        )

    # --- ports ------------------------------------------------------------------------
    @_translated
    def get_ports(self) -> list[PortInfo]:
        c = self._c()
        ids = self._all_ports()
        infos = c.get_port_info(ports=ids)
        result = []
        for pid, info in zip(ids, infos, strict=True):
            port = c.get_port(pid)
            streams = port.get_all_streams() if hasattr(port, "get_all_streams") else {}
            result.append(
                map_port_info(
                    pid,
                    info,
                    owner=port.get_owner(),
                    acquired=bool(port.is_acquired()),
                    state=getattr(port, "state", None),
                    service_mode=bool(port.is_service_mode_on()),
                    stream_count=len(streams or {}),
                ).model_copy(
                    update=self._disc.port_fields(
                        pid, self._discovery_possible(pid, info.get("driver"))
                    )
                )
            )
        return result

    @_translated
    def acquire(self, ports: Sequence[int], force: bool = False) -> None:
        c = self._c()
        if not force:
            me = self._config.username if self._config else None
            for pid in ports:
                owner = _opt_str(c.get_port(pid).get_owner())
                if owner and owner != me:
                    raise PortOwnedError(f"port {pid} is owned by {owner!r}; use force to take it")
        c.acquire(ports=list(ports), force=force)

    @_translated
    def release(self, ports: Sequence[int]) -> None:
        self._discovery_off([p for p in ports if p in self._disc.active])
        self._c().release(ports=list(ports))

    @_translated
    def reset(self, ports: Sequence[int]) -> None:
        self._c().reset(ports=list(ports))

    @_translated
    def set_service_mode(self, ports: Sequence[int], enabled: bool) -> None:
        self._c().set_service_mode(ports=list(ports), enabled=enabled)

    @_translated
    def set_port_ipv4(self, port: int, src_ipv4: str, dst_ipv4: str) -> None:
        """L3 mode (#50): the port's own address and its next hop; TRex resolves the next
        hop's MAC address with ARP. TRex allows this only in service mode: switched on for
        the call if it is off."""
        c = self._c()
        was_on = bool(c.get_port(port).is_service_mode_on())
        if not was_on:
            c.set_service_mode(ports=[port], enabled=True)
        try:
            c.set_l3_mode(port, src_ipv4, dst_ipv4)
        finally:
            if not was_on:
                c.set_service_mode(ports=[port], enabled=False)

    # --- traffic ----------------------------------------------------------------------
    @_translated
    def load_profile(self, request: ProfileRequest) -> None:
        c = self._c()
        if not os.path.isfile(request.path):
            raise InvalidProfileError(f"profile file not found: {request.path}")
        api = load_stl_api(self._client_path)
        try:
            # Like the TRex console ("start -f ... -p 0 1"): build the streams per port with
            # direction/port_id, then add them. Building everything first means a profile that
            # fails on one port leaves no port half-loaded (#21).
            per_port = []
            for pid in request.ports:
                profile = api.STLProfile.load(
                    request.path,
                    direction=request.direction(pid),
                    port_id=pid,
                    **request.tunables,
                )
                if profile is None:  # TRex returns None when the profile's argparse fails
                    raise InvalidProfileError(
                        f"{request.path}: the profile rejected its tunables "
                        "(missing required or invalid tunables?)"
                    )
                per_port.append((pid, profile.get_streams()))
            for pid, streams in per_port:
                c.add_streams(streams, ports=[pid])
        except TrexGuiError:
            raise
        except Exception as exc:
            if type(exc).__name__.startswith("TRex"):
                err = translate_error(exc)
                if type(err) is TrexGuiError:
                    err = InvalidProfileError(err.message)
                raise err from exc
            # profile code itself raised (syntax error, bad tunable, ...)
            raise InvalidProfileError(f"failed to load {request.path}: {exc}") from exc
        except SystemExit as exc:
            # profile code called argparse on missing/invalid tunables (or sys.exit):
            # must never take the bridge down
            raise InvalidProfileError(
                f"{request.path}: the profile exited (missing or invalid tunables?): {exc}"
            ) from exc

    @_translated
    def remove_all_streams(self, ports: Sequence[int]) -> None:
        self._c().remove_all_streams(ports=list(ports))

    @_translated
    def start(self, request: StartRequest) -> None:
        self._c().start(
            ports=list(request.ports),
            mult=request.mult,
            duration=request.duration,
            force=request.force,
        )

    @_translated
    def stop(self, ports: Sequence[int], force: bool = False) -> None:
        c = self._c()
        ids = list(ports)
        if not force:
            c.stop(ports=ids)
            return
        # TRex accepts stop only from the port owner (verified on v3.08): take over the ports
        # we do not own, stop, then release those again so nobody is left blocked by us.
        taken = [pid for pid in ids if not c.get_port(pid).is_acquired()]
        if taken:
            c.acquire(ports=taken, force=True)
        try:
            c.stop(ports=ids)
        finally:
            if taken:
                c.release(ports=taken)

    @_translated
    def pause(self, ports: Sequence[int]) -> None:
        self._c().pause(ports=list(ports))

    @_translated
    def resume(self, ports: Sequence[int]) -> None:
        self._c().resume(ports=list(ports))

    @_translated
    def update(self, ports: Sequence[int], mult: str, force: bool = False) -> None:
        self._c().update(ports=list(ports), mult=mult, force=force)

    # --- telemetry --------------------------------------------------------------------
    @_translated
    def get_stats(self, ports: Sequence[int] | None = None) -> StatsSnapshot:
        c = self._c()
        ids = self._all_ports() if ports is None else list(ports)
        return map_stats(c.get_stats(ports=ids), ids)

    @_translated
    def clear_stats(self, ports: Sequence[int] | None = None, pgids: bool = True) -> None:
        c = self._c()
        c.clear_stats(
            ports=self._all_ports() if ports is None else list(ports),
            clear_flow_stats=pgids,
            clear_latency_stats=pgids,
        )

    def pop_events(self) -> list[Event]:
        if self._client is None:
            return []
        events = []
        while self._client.has_events():
            ev = self._client.pop_event()
            if ev is None:
                break
            events.append(map_event(ev))
        return events

    @_translated
    def get_pgid_stats(self) -> PgidStats:
        c = self._c()
        active = c.get_active_pgids() or {}
        ids = sorted({*active.get("flow_stats", []), *active.get("latency", [])})
        if not ids:
            return PgidStats(timestamp=time.time())
        return map_pgid_stats(c.get_pgid_stats(ids[:1024]))

    # --- LLDP/CDP discovery (#26) -----------------------------------------------------------
    @_translated
    def sync_discovery(self, ports: Sequence[int], identity: DiscoveryIdentity) -> None:
        """Filtered service mode (only non-TCP/UDP frames reach the CPU, test traffic keeps
        running), one capture with an LLDP/CDP filter on all discovery ports, and our own
        advertisements via push_packets. Checks the real port/capture state every time, so a
        reset or release by anyone heals on the next call."""
        c = self._c()
        d = self._disc
        now = time.time()
        all_ports = self._all_ports()
        unknown = [p for p in all_ports if p not in d.drivers]
        if unknown:
            for pid, info in zip(unknown, c.get_port_info(ports=unknown), strict=True):
                d.drivers[pid] = str(info.get("driver") or "")
        wanted = {p for p in ports if p in all_ports}
        d.wanted, d.identity = wanted, identity
        for pid in all_ports:
            if pid not in wanted or not self._discovery_possible(pid):
                if pid in d.active or pid in d.note:
                    self._discovery_off([pid])
                continue
            port = c.get_port(pid)
            if not port.is_acquired():
                d.note[pid] = "acquire the port to run discovery"
                d.active.discard(pid)
                d.by_us.discard(pid)
                d.table.clear(pid)
                continue
            if not (port.is_service_mode_on() or port.is_service_filtered_mode_on()):
                try:
                    c.set_service_mode(
                        ports=[pid], enabled=False, filtered=True, mask=_NO_TCP_UDP_MASK
                    )
                except Exception as e:
                    # DPDK ports without --software (#52): TRex refuses filtered service mode.
                    # Remember it until the next connection (a TRex restart reconnects).
                    if not _needs_software(e):
                        raise
                    d.needs_software = True
                    self._discovery_off([pid])
                    continue
                # ASTF switches service mode for the whole server at once (#29)
                d.by_us.update([pid] if self.service_mode_per_port else all_ports)
            d.active.add(pid)
            d.note.pop(pid, None)
        self._discovery_capture(now)
        self._discovery_promisc()
        self._discovery_advertise(now)
        d.table.expire(now)

    def set_software_mode(self, software: bool | None) -> None:
        self._software_mode = software

    def _discovery_possible(self, pid: int, driver: str | None = None) -> bool:
        """LLDP/CDP needs filtered service mode. Linux interface (af_packet) ports always have
        it; DPDK ports only when TRex runs with --software (#52). Not known (TRex not started
        by the daemon): possible until TRex refuses it."""
        d = self._disc
        if driver is not None:
            d.drivers[pid] = str(driver)
        drv = d.drivers.get(pid)
        if drv is None or drv == AF_PACKET_DRIVER:
            return True  # af_packet: always; driver not read yet: assume yes
        return not d.needs_software and self._software_mode is not False

    def _discovery_promisc(self) -> None:
        """Linux interface ports (#42): the multicast filter of the kernel drops LLDP/CDP before
        TRex sees them. In promiscuous mode, the af_packet driver sets IFF_PROMISC on the
        interface, so the frames arrive. Each port is checked once per capture (a reset removes
        the capture, so the check runs again); a mode that someone else set stays as it is."""
        c, d = self._c(), self._disc
        todo = sorted(d.active - d.promisc_checked)
        if not todo:
            return
        for pid, info in zip(todo, c.get_port_info(ports=todo), strict=True):
            d.promisc_checked.add(pid)
            if (
                info.get("driver") != AF_PACKET_DRIVER
                or info.get("prom") == "on"
                or not info.get("is_prom_supported", True)
            ):
                continue
            try:
                c.set_port_attr(ports=[pid], promiscuous=True)
            except Exception as e:
                log.warning("port %s: setting promiscuous mode failed: %r", pid, e)
                d.note[pid] = (
                    "cannot set promiscuous mode: LLDP/CDP from the peer may not arrive "
                    "(Linux interface)"
                )
                continue
            d.promisc_by_us.add(pid)

    def _discovery_capture(self, now: float) -> None:
        c, d = self._c(), self._disc
        running = d.capture_id is not None and d.capture_id in (c.get_capture_status() or {})
        if running and d.capture_ports == d.active:
            out: list[dict[str, Any]] = []
            c.fetch_capture_packets(d.capture_id, out, pkt_count=1000)
            for pkt in out:
                n = lldp.parse_frame(bytes(pkt.get("binary", b"")))
                if n is not None and pkt.get("port") in d.active:
                    d.table.update(int(pkt["port"]), n, now)
            return
        if running:
            with contextlib.suppress(Exception):
                c.stop_capture(d.capture_id)
        d.capture_id, d.capture_ports = None, set()
        if d.active:
            cap = c.start_capture(
                rx_ports=sorted(d.active), limit=1000, mode="cyclic", bpf_filter=lldp.BPF_FILTER
            )
            d.capture_id, d.capture_ports = cap["id"], set(d.active)
            d.promisc_checked.clear()  # new capture (maybe after a reset): check again
            d.advertised.clear()  # new capture: advertise now, so peers answer into it
            d.fast = dict.fromkeys(d.active, lldp.FAST_COUNT)

    def _discovery_advertise(self, now: float) -> None:
        c, d = self._c(), self._disc

        def interval(p: int) -> float:
            return lldp.FAST_INTERVAL if d.fast.get(p, 0) > 0 else d.interval

        due = [p for p in sorted(d.active) if now - d.advertised.get(p, 0) >= interval(p)]
        if not due:
            return
        infos = dict(zip(due, c.get_port_info(ports=due), strict=True))
        version = "TRex"
        with contextlib.suppress(Exception):
            version = f"TRex {c.get_server_version().get('version', '')}".strip()
        for pid in due:
            mac = _opt_str(infos[pid].get("src_mac"))
            if not mac:
                d.note[pid] = "the port has no MAC address; not advertising"
                continue
            frames = lldp.advertisement(
                mac,
                pid,
                d.identity.port_names.get(pid),
                d.identity.system_name,
                d.identity.system_description,
                version,
            )
            # PacketBuffer without port MACs: keep the LLDP/CDP multicast destination
            c.push_packets(
                [_packet_buffer()(f, port_src=False, port_dst=False) for f in frames],
                ports=[pid],
            )
            d.advertised[pid] = now
            if d.fast.get(pid, 0) > 0:
                d.fast[pid] -= 1

    def _discovery_off(self, ports: Sequence[int]) -> None:
        """Stop discovery on ports: stop the capture first (TRex keeps a port in service mode
        while a capture uses it), then back out of the filtered mode we set."""
        d = self._disc
        c = self._client
        for pid in ports:
            d.active.discard(pid)
            d.advertised.pop(pid, None)
            d.fast.pop(pid, None)
            d.note.pop(pid, None)
            d.table.clear(pid)
            d.promisc_checked.discard(pid)
            if pid in d.promisc_by_us:
                d.promisc_by_us.discard(pid)
                try:  # back out of the promiscuous mode we set (#42)
                    if c is not None and c.get_port(pid).is_acquired():
                        c.set_port_attr(ports=[pid], promiscuous=False)
                except Exception as e:
                    log.warning("port %s: leaving promiscuous mode failed: %r", pid, e)
        if d.capture_id is not None and d.capture_ports != d.active:
            if c is not None:
                try:
                    c.stop_capture(d.capture_id)
                except Exception as e:  # already gone (reset/release by someone else)
                    log.debug("stopping the discovery capture: %r", e)
            d.capture_id, d.capture_ports = None, set()
        if self.service_mode_per_port:
            leave = [pid for pid in ports if pid in d.by_us]
            d.by_us.difference_update(ports)
        elif not d.active and d.by_us:
            # server-wide mode (ASTF): leave it only when no port uses discovery any more
            leave, d.by_us = [min(d.by_us)], set()
        else:
            leave = []
        for pid in leave:
            if c is None:
                break
            try:
                port = c.get_port(pid)
                if port.is_acquired() and port.is_service_filtered_mode_on():
                    c.set_service_mode(ports=[pid], enabled=False, filtered=False)
            except Exception as e:
                log.warning("port %s: leaving the discovery service mode failed: %r", pid, e)


#: DPDK driver of Linux interface ports (--vdev=net_af_packetN,iface=...)
AF_PACKET_DRIVER = "net_af_packet"

_NO_TCP_UDP_MASK = 1  # trex.common.trex_client.NO_TCP_UDP_MASK

NEEDS_SOFTWARE_NOTE = "not available"
NEEDS_SOFTWARE_HINT = (
    "LLDP/CDP is not available on this DPDK port, because TRex does not run in software "
    'mode. To use it: 1. Edit the server and turn on "Software mode (--software, any '
    'NIC)". 2. Stop TRex and start it again (all traffic stops). Software mode sends all '
    "received frames through the CPU, thus the maximum packet rate is lower."
)


def _needs_software(exc: Exception) -> bool:
    """TRex without --software refuses filtered service mode on DPDK ports (#52):
    "TRex must be at --software mode for filtered service!"."""
    text = str(exc).lower()
    return "--software" in text and "filtered" in text


class _DiscoveryState:
    """Per-connection LLDP/CDP state of the STL adapter."""

    def __init__(self) -> None:
        self.wanted: set[int] = set()
        self.active: set[int] = set()
        self.by_us: set[int] = set()  # ports put into filtered service mode by discovery
        self.promisc_by_us: set[int] = set()  # af_packet ports set promiscuous by discovery
        self.promisc_checked: set[int] = set()
        self.note: dict[int, str] = {}
        self.drivers: dict[int, str] = {}  # port driver, read once per connection
        self.needs_software = False  # TRex refused filtered service mode (#52)
        self.advertised: dict[int, float] = {}
        self.fast: dict[int, int] = {}  # fast-start advertisements left per port
        self.capture_id: int | None = None
        self.capture_ports: set[int] = set()
        self.identity = DiscoveryIdentity()
        self.table = lldp.NeighborTable()
        self.interval = lldp.ADVERTISE_INTERVAL

    def port_fields(self, pid: int, available: bool = True) -> dict[str, Any]:
        if not available:  # #52: switched off, whatever the stored setting is
            return {
                "discovery": False,
                "discovery_available": False,
                "discovery_active": False,
                "discovery_note": NEEDS_SOFTWARE_NOTE,
                "discovery_hint": NEEDS_SOFTWARE_HINT,
                "neighbors": [],
            }
        return {
            "discovery": pid in self.wanted,
            "discovery_available": True,
            "discovery_active": pid in self.active,
            "discovery_note": self.note.get(pid),
            "discovery_hint": None,
            "neighbors": [
                NeighborInfo(**vars(n), last_seen=seen) for n, seen in self.table.get(pid)
            ],
        }


def _mode_mismatch(exc: Exception) -> str | None:
    """ "RPC configuration mismatch - server RPC configuration: 'ASTF', client ...: 'STL'" ->
    "ASTF" (verified on v3.08)."""
    m = re.search(r"server RPC configuration:\s*'(\w+)'", str(exc))
    return m.group(1).upper() if m else None


def _packet_buffer() -> Any:
    """``PacketBuffer`` of the official client (trex.common.trex_client): the STL API exports
    it, the ASTF API doesn't, so take it from the shared module for both modes (#29)."""
    import importlib

    return importlib.import_module("trex.common.trex_client").PacketBuffer
