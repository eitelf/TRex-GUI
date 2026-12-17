"""Adapter interface.

The interface is synchronous on purpose. The TRex client is synchronous and not thread-safe,
so the service layer runs each adapter on its own dedicated worker thread.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Sequence

from .models import (
    AstfStartRequest,
    AstfStats,
    ConnectionConfig,
    DiscoveryIdentity,
    Event,
    PgidStats,
    PortInfo,
    ProfileRequest,
    ServerInfo,
    StartRequest,
    StatsSnapshot,
)


class TrexAdapter(ABC):
    # --- connection -------------------------------------------------------------------
    @abstractmethod
    def connect(self, config: ConnectionConfig) -> ServerInfo: ...

    @abstractmethod
    def disconnect(self, stop_traffic: bool = True, release_ports: bool = True) -> None: ...

    @abstractmethod
    def is_connected(self) -> bool: ...

    @abstractmethod
    def get_server_info(self) -> ServerInfo: ...

    # --- ports ------------------------------------------------------------------------
    @abstractmethod
    def get_ports(self) -> list[PortInfo]: ...

    @abstractmethod
    def acquire(self, ports: Sequence[int], force: bool = False) -> None: ...

    @abstractmethod
    def release(self, ports: Sequence[int]) -> None: ...

    @abstractmethod
    def reset(self, ports: Sequence[int]) -> None:
        """Force-acquire, stop, remove streams and clear stats."""

    @abstractmethod
    def set_service_mode(self, ports: Sequence[int], enabled: bool) -> None: ...

    def set_port_ipv4(self, port: int, src_ipv4: str, dst_ipv4: str) -> None:
        """Give the port an IPv4 address and a next hop (L3 mode, #50)."""
        from .errors import InvalidStateError

        raise InvalidStateError("this adapter cannot set port addresses")

    # --- traffic ----------------------------------------------------------------------
    @abstractmethod
    def load_profile(self, request: ProfileRequest) -> None: ...

    @abstractmethod
    def remove_all_streams(self, ports: Sequence[int]) -> None: ...

    @abstractmethod
    def start(self, request: StartRequest) -> None: ...

    @abstractmethod
    def stop(self, ports: Sequence[int], force: bool = False) -> None:
        """Stop traffic. With ``force``, ports this session does not own (traffic started by
        the TRex console, another GUI or a script) are taken over, stopped and released (#16).
        """

    @abstractmethod
    def pause(self, ports: Sequence[int]) -> None: ...

    @abstractmethod
    def resume(self, ports: Sequence[int]) -> None: ...

    @abstractmethod
    def update(self, ports: Sequence[int], mult: str, force: bool = False) -> None: ...

    # --- telemetry --------------------------------------------------------------------
    @abstractmethod
    def get_stats(self, ports: Sequence[int] | None = None) -> StatsSnapshot: ...

    @abstractmethod
    def clear_stats(self, ports: Sequence[int] | None = None, pgids: bool = True) -> None:
        """Set the counters of ``ports`` (None: all) to zero. ``pgids`` also clears the pg_id
        flow/latency statistics, which TRex keeps for the whole server (STL)."""

    @abstractmethod
    def pop_events(self) -> list[Event]:
        """Return and clear pending async server events."""

    @abstractmethod
    def get_pgid_stats(self) -> PgidStats:
        """Flow/latency statistics for all active packet group ids (empty if none)."""

    def sync_discovery(self, ports: Sequence[int], identity: DiscoveryIdentity) -> None:
        """Keep LLDP/CDP discovery running on exactly ``ports`` (#26): listen for neighbors
        and advertise ``identity`` on the ones this session owns, stop it on all others.
        Called periodically by the bridge; adapters without discovery ignore it."""
        return None

    def set_software_mode(self, software: bool | None) -> None:
        """Tell the adapter if TRex runs with --software (from the daemon; None: not known).
        DPDK ports can do LLDP/CDP only in software mode (#52)."""
        return None

    #: TRex mode this adapter drives ("STL" or "ASTF")
    mode: str = "STL"

    def start_astf(self, request: AstfStartRequest) -> None:
        """Start the loaded ASTF profile (#8). Only ASTF adapters implement it."""
        from .errors import InvalidStateError

        raise InvalidStateError("this server runs Stateless (STL), not ASTF")

    def get_astf_stats(self) -> AstfStats:
        """Flow counters and latency of an ASTF server (#8)."""
        from .errors import InvalidStateError

        raise InvalidStateError("this server runs Stateless (STL), not ASTF")
