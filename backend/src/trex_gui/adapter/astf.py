"""Real adapter over the official TRex Advanced Stateful client (``trex.astf.api.ASTFClient``,
#8).

ASTF works on the whole server at once: TRex acquires, loads and starts on all ports, with the
client side of each flow on the even ports and the server side on the odd ones. Connection,
ports, port statistics and events work like STL and are shared with :class:`STLAdapter`; only
the traffic calls and the flow statistics differ. Only ``@client_api`` methods are used (D-001).
"""

from __future__ import annotations

import os
import time
from collections.abc import Mapping, Sequence
from typing import Any

from .errors import (
    ApiTimeoutError,
    InvalidProfileError,
    InvalidStateError,
    PortOwnedError,
    TrexGuiError,
)
from .models import (
    AstfLatency,
    AstfSide,
    AstfStartRequest,
    AstfStats,
    ConnectionConfig,
    PgidStats,
    PortInfo,
    PortState,
    ProfileRequest,
    StartRequest,
)
from .stl import STLAdapter, _opt_str, _translated
from .trex_loader import load_astf_api

CLEAR_TIMEOUT = 30.0  # seconds to wait for TRex to confirm a cleared profile

# profile states (trex.astf.trex_astf_client.astf_states) -> what the UI shows
_PROFILE_STATES = {
    "STATE_IDLE": "idle",
    "STATE_ASTF_LOADED": "loaded",
    "STATE_TX": "transmitting",
}


def _int(d: Mapping[str, Any], *keys: str) -> int:
    return int(sum(d.get(k, 0) or 0 for k in keys))


def map_astf_side(d: Mapping[str, Any], client: bool) -> AstfSide:
    """TRex's per-side traffic counters (zeros are left out by TRex) -> AstfSide."""
    opened = ("tcps_connects", "udps_connects") if client else ("tcps_accepts", "udps_accepts")
    return AstfSide(
        active_flows=float(d.get("m_active_flows", 0) or 0),
        established_flows=float(d.get("m_est_flows", 0) or 0),
        connects=_int(d, *opened),
        closed=_int(d, "tcps_closed", "udps_closed"),
        tx_bytes=_int(d, "tcps_sndbyte", "udps_sndbyte"),
        rx_bytes=_int(d, "tcps_rcvbyte", "udps_rcvbyte"),
        tx_l7_bps=float(d.get("m_tx_bw_l7_r", 0) or 0),
        rx_l7_bps=float(d.get("m_rx_bw_l7_r", 0) or 0),
        errors={
            k: int(v)
            for k, v in sorted(d.items())
            if (k.startswith("err_") or "drop" in k) and isinstance(v, int | float) and v
        },
    )


def map_astf_latency(raw: Mapping[Any, Any]) -> list[AstfLatency]:
    """``get_stats()["latency"]``: per port ``hist`` + ``stats`` (verified on v3.08)."""
    out = []
    for key, v in sorted(raw.items(), key=lambda kv: int(kv[0])):
        if not isinstance(v, Mapping):
            continue
        hist, st = v.get("hist", {}) or {}, v.get("stats", {}) or {}
        out.append(
            AstfLatency(
                port=int(key),
                tx_pkts=int(st.get("m_tx_pkt_ok", 0) or 0),
                rx_pkts=int(st.get("m_pkt_ok", 0) or 0),
                min_usec=float(hist.get("min_usec", 0) or 0) if hist.get("cnt") else 0.0,
                avg_usec=float(hist.get("s_avg", 0) or 0),
                max_usec=float(hist.get("max_usec", 0) or 0),
                jitter_usec=float(st.get("m_jitter", 0) or 0),
                seq_errors=int(st.get("m_seq_error", 0) or 0),
                histogram={
                    int(b["key"]): int(b["val"])
                    for b in hist.get("histogram", []) or []
                    if isinstance(b, Mapping)
                },
            )
        )
    return out


def map_astf_stats(raw: Mapping[Any, Any], profile_state: str) -> AstfStats:
    traffic = raw.get("traffic", {}) or {}
    glob = raw.get("global", {}) or {}
    return AstfStats(
        timestamp=time.time(),
        profile_state=_PROFILE_STATES.get(profile_state, "busy"),
        cps=float(glob.get("tx_cps", 0) or 0),
        expected_cps=float(glob.get("tx_expected_cps", 0) or 0),
        client=map_astf_side(traffic.get("client", {}) or {}, client=True),
        server=map_astf_side(traffic.get("server", {}) or {}, client=False),
        latency=map_astf_latency(raw.get("latency", {}) or {}),
    )


class ASTFAdapter(STLAdapter):
    mode = "ASTF"
    # LLDP/CDP (#29) is inherited from the STL adapter; only the service mode differs
    service_mode_per_port = False

    def _load_api(self) -> Any:
        return load_astf_api(self._client_path)

    def _new_client(self, api: Any, config: ConnectionConfig) -> Any:
        return api.ASTFClient(
            username=config.username,
            server=config.host,
            sync_port=config.sync_port,
            async_port=config.async_port,
            verbose_level="error",
            sync_timeout=config.sync_timeout,
            async_timeout=config.async_timeout,
        )

    # --- ports: ASTF always takes the whole server -------------------------------------
    def _profile_state(self) -> str:
        states = self._c().get_profiles_state() or {}
        return next(iter(states.values()), "STATE_IDLE")

    @_translated
    def get_ports(self) -> list[PortInfo]:
        """Port state from the profile state: syncing port info resets ASTF port objects to
        "idle" even while traffic runs (verified on v3.08), the profile state stays right."""
        state = _PROFILE_STATES.get(self._profile_state(), "busy")
        port_state = {
            "idle": PortState.IDLE,
            "loaded": PortState.STREAMS,
            "transmitting": PortState.TRANSMITTING,
        }.get(state, PortState.TRANSMITTING)  # parse/build/cleanup: busy, stoppable
        return [
            p.model_copy(update={"state": port_state, "stream_count": 0 if state == "idle" else 1})
            for p in super().get_ports()
        ]

    @_translated
    def acquire(self, ports: Sequence[int], force: bool = False) -> None:
        c = self._c()
        if not force:
            me = self._config.username if self._config else None
            for pid in self._all_ports():
                owner = _opt_str(c.get_port(pid).get_owner())
                if owner and owner != me:
                    raise PortOwnedError(
                        f"port {pid} is owned by {owner!r}; ASTF needs all ports, use force"
                    )
        c.acquire(force=force)

    @_translated
    def release(self, ports: Sequence[int]) -> None:
        # ASTF releases all ports: first undo what discovery set while we still own them
        self._discovery_off(list(self._disc.active))
        self._c().release()

    @_translated
    def reset(self, ports: Sequence[int]) -> None:
        self._c().reset()

    def _require_all_owned(self) -> Any:
        c = self._c()
        missing = [p for p in self._all_ports() if not c.get_port(p).is_acquired()]
        if missing:
            from .errors import PortNotAcquiredError

            raise PortNotAcquiredError(
                f"ASTF runs on all ports: acquire them first (not acquired: {missing})"
            )
        return c

    # --- traffic ------------------------------------------------------------------------
    @_translated
    def load_profile(self, request: ProfileRequest) -> None:
        """ASTF loads one profile for the whole server; ports and directions don't apply."""
        c = self._require_all_owned()
        if not os.path.isfile(request.path):
            raise InvalidProfileError(f"{request.path}: file not found on the bridge host")
        try:
            c.load_profile(request.path, tunables=dict(request.tunables))
        except SystemExit as e:  # argparse in the profile on bad tunables
            raise InvalidProfileError(
                f"{request.path}: the profile exited ({e.code}); check its tunables"
            ) from e
        except TrexGuiError:
            raise
        except Exception as e:
            if type(e).__name__.startswith("TRex"):
                raise InvalidProfileError(f"{request.path}: {getattr(e, 'msg', e)}") from e
            raise InvalidProfileError(f"{request.path}: {e}") from e

    @_translated
    def remove_all_streams(self, ports: Sequence[int]) -> None:
        """Clear the loaded profile. The client's blocking clear first waits to *see* a
        transient state; when TRex goes loaded -> idle faster than the event loop notices, it
        waits forever (hit on v3.08). So: send without blocking, then wait for "idle" with a
        limit."""
        c = self._require_all_owned()
        c.clear_profile(block=False)
        deadline = time.monotonic() + CLEAR_TIMEOUT
        while self._profile_state() != "STATE_IDLE":
            if time.monotonic() > deadline:
                raise ApiTimeoutError(
                    f"TRex did not confirm clearing the profile within {CLEAR_TIMEOUT:.0f} s"
                )
            time.sleep(0.05)

    @_translated
    def clear_stats(self, ports: Sequence[int] | None = None, pgids: bool = True) -> None:
        """ASTF: the port counters and the client/server flow counters (one profile for the
        whole server, so ``ports`` and ``pgids`` don't narrow it down)."""
        self._c().clear_stats(ports=self._all_ports(), clear_traffic=True)

    @_translated
    def start_astf(self, request: AstfStartRequest) -> None:
        self._require_all_owned().start(
            mult=request.mult,
            duration=request.duration,
            nc=request.nc,
            latency_pps=request.latency_pps,
            ipv6=request.ipv6,
            block=True,
        )

    def start(self, request: StartRequest) -> None:
        """The STL-style start: a plain number multiplier is accepted for ASTF."""
        try:
            mult = float(request.mult)
        except ValueError:
            raise InvalidStateError(
                f"ASTF needs a number as multiplier (connections/s factor), got {request.mult!r}"
            ) from None
        self.start_astf(AstfStartRequest(mult=mult, duration=request.duration))

    @_translated
    def stop(self, ports: Sequence[int], force: bool = False) -> None:
        c = self._c()
        if not force:
            self._require_all_owned().stop()
            return
        # traffic started elsewhere (#16): take the whole server over, stop, give it back
        taken = [p for p in self._all_ports() if not c.get_port(p).is_acquired()]
        if taken:
            c.acquire(force=True)
        try:
            c.stop()
        finally:
            if taken:
                c.release()

    def pause(self, ports: Sequence[int]) -> None:
        raise InvalidStateError("ASTF traffic can't be paused; stop it or change the rate")

    def resume(self, ports: Sequence[int]) -> None:
        raise InvalidStateError("ASTF traffic can't be paused; stop it or change the rate")

    @_translated
    def update(self, ports: Sequence[int], mult: str, force: bool = False) -> None:
        try:
            value = float(mult)
        except ValueError:
            raise InvalidStateError(
                f"ASTF needs a number as multiplier (connections/s factor), got {mult!r}"
            ) from None
        if value <= 0:
            raise InvalidStateError("the multiplier must be greater than 0")
        self._require_all_owned().update(mult=value)

    # --- telemetry ----------------------------------------------------------------------
    @_translated
    def get_astf_stats(self) -> AstfStats:
        # all ports explicitly: without ports the client uses the *acquired* ones and fails with
        # "action requires at least one port" until a port is acquired (#28)
        c = self._c()
        return map_astf_stats(c.get_stats(ports=self._all_ports()), self._profile_state())

    def get_pgid_stats(self) -> PgidStats:
        return PgidStats(timestamp=time.time())  # ASTF has no packet groups
