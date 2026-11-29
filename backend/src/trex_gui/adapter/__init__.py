"""Adapter layer: the only code allowed to talk to the TRex client API.

See DECISIONS.md D-001 and D-002.
"""

from .base import TrexAdapter
from .errors import (
    ApiTimeoutError,
    ApiVersionMismatchError,
    ConnectionFailedError,
    InvalidProfileError,
    InvalidStateError,
    NotConnectedError,
    PortNotAcquiredError,
    PortOwnedError,
    TrexGuiError,
)
from .fake import FakeTrexAdapter
from .models import (
    ConnectionConfig,
    Event,
    EventSeverity,
    GlobalStats,
    PortInfo,
    PortState,
    PortStats,
    ProfileRequest,
    ServerInfo,
    StartRequest,
    StatsSnapshot,
)

__all__ = [
    "ApiTimeoutError",
    "ApiVersionMismatchError",
    "ConnectionConfig",
    "ConnectionFailedError",
    "Event",
    "EventSeverity",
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
