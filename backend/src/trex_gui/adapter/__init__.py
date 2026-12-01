"""Adapter layer: the only code allowed to talk to the TRex client API.

See DECISIONS.md D-001 and D-002.
"""

from .base import TrexAdapter
from .errors import (
    ApiTimeoutError,
    ApiVersionMismatchError,
    ClientNotFoundError,
    ConnectionFailedError,
    InvalidProfileError,
    InvalidStateError,
    NameConflictError,
    NotConnectedError,
    PortGroupError,
    PortNotAcquiredError,
    PortOwnedError,
    ServerNotFoundError,
    TrexGuiError,
)
from .fake import FakeTrexAdapter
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

__all__ = [
    "DiscoveryIdentity",
    "NeighborInfo",
    "ApiTimeoutError",
    "ApiVersionMismatchError",
    "ClientNotFoundError",
    "NameConflictError",
    "PortGroupError",
    "ServerNotFoundError",
    "ConnectionConfig",
    "ConnectionFailedError",
    "Event",
    "EventSeverity",
    "FlowStats",
    "LatencyStats",
    "PgidStats",
    "FakeTrexAdapter",
    "GlobalStats",
    "InvalidProfileError",
    "InvalidStateError",
    "NotConnectedError",
    "PortInfo",
    "PortNotAcquiredError",
    "PortOwnedError",
    "PortState",
    "PortStats",
    "ProfileRequest",
    "ServerInfo",
    "StartRequest",
    "StatsSnapshot",
    "TrexAdapter",
    "TrexGuiError",
]
