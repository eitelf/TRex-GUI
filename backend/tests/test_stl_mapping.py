"""Unit tests for the STL adapter's pure mapping helpers. The sample dicts mirror real
TRex v3.08 output (keys checked against a live server, 2026-11-29)."""

from types import SimpleNamespace

import pytest

from trex_gui.adapter import (
    ApiTimeoutError,
    ApiVersionMismatchError,
    ConnectionFailedError,
    EventSeverity,
    PortNotAcquiredError,
    PortOwnedError,
    PortState,
    TrexGuiError,
)
from trex_gui.adapter.stl import (
    map_event,
    map_global_stats,
    map_port_info,
    map_stats,
    translate_error,
)

PORT0 = {
    "opackets": 3000,
    "ipackets": 0,
    "obytes": 192000,
    "ibytes": 0,
    "oerrors": 0,
    "ierrors": 0,
    "tx_bps": 460517.25,
    "tx_pps": 899.45,
    "tx_bps_L1": 604428.9,
    "tx_util": 0.006,
    "rx_bps": 0.0,
    "rx_pps": 0.0,
    "rx_bps_L1": 0.0,
    "rx_util": 0.0,
}
GLOBAL = {
    "cpu_util": 1.5,
    "rx_cpu_util": 0.2,
    "tx_pps": 899.45,
    "rx_pps": 899.0,
    "tx_bps": 460517.25,
    "rx_bps": 460000.0,
    "rx_drop_bps": 0.0,
    "queue_full": 0,
    "bw_per_core": 0.1,
}


def test_map_stats():
    raw = {
        0: PORT0,
        1: {**PORT0, "opackets": 0, "ipackets": 3000},
        "total": PORT0,
        "global": GLOBAL,
    }
    s = map_stats(raw, [0, 1])
    assert s.ports[0].opackets == 3000
    assert s.ports[0].tx_bps_l1 == pytest.approx(604428.9)
    assert s.ports[1].ipackets == 3000
    assert s.total.port_id is None
    assert s.global_.cpu_util == 1.5


def test_map_global_tolerates_missing_and_none():
    g = map_global_stats({"cpu_util": None})
    assert g.cpu_util == 0.0 and g.queue_full == 0


def test_map_port_info():
    info = {
        "driver": "net_memif",
        "description": "N/A",
        "speed": 10.0,
        "link": "UP",
        "src_mac": "02:00:00:00:00:00",
        "src_ipv4": "1.1.1.1",
    }
    p = map_port_info(
        0, info, owner="alice", acquired=True, state=2, service_mode=False, stream_count=1
    )
    assert p.driver == "net_memif"
    assert p.description is None
    assert p.link_up is True
    assert p.state is PortState.TRANSMITTING
    assert p.owner == "alice"


def test_map_port_info_unknowns():
    p = map_port_info(
        3,
        {"link": "N/A", "speed": "N/A", "src_ipv4": "-"},
        owner="",
        acquired=False,
        state=None,
        service_mode=False,
        stream_count=0,
    )
    assert p.link_up is None and p.speed_gbps is None and p.src_ipv4 is None
    assert p.owner is None and p.state is PortState.UNKNOWN


@pytest.mark.parametrize(
    ("ev_type", "severity"),
    [
        ("info", EventSeverity.INFO),
        ("warning", EventSeverity.WARNING),
        ("error", EventSeverity.ERROR),
    ],
)
def test_map_event(ev_type, severity):
    ev = map_event(SimpleNamespace(origin="server", ev_type=ev_type, msg="Port 0 job done"))
    assert ev.severity is severity and ev.message == "Port 0 job done"


class TRexError(Exception):  # stand-in with the same class name as the real one
    def __init__(self, msg):
        super().__init__(msg)
        self.msg = msg


class TRexTimeoutError(TRexError):
    pass


@pytest.mark.parametrize(
    ("exc", "expected"),
    [
        (TRexTimeoutError("timeout after 3 sec"), ApiTimeoutError),
        (TRexError("Mismatch between client and server versions"), ApiVersionMismatchError),
        (
            TRexError("*** [RPC] - Failed to get server response from tcp://x:4501"),
            ConnectionFailedError,
        ),
        (TRexError("Port 0 is owned by 'bob'"), PortOwnedError),
        (TRexError("Port(s) [0] are not owned by you"), PortNotAcquiredError),
        (TRexError("something else"), TrexGuiError),
    ],
)
def test_translate_error(exc, expected):
    err = translate_error(exc)
    assert type(err) is expected
    assert err.message
