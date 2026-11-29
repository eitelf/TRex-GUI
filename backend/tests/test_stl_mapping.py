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


# --- TCP reachability probe (#5: distinct refused / timeout messages) -----------------
def _listening_socket():
    import socket

    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen()
    return s


def test_probe_ok():
    from trex_gui.adapter.stl import probe_tcp

    with _listening_socket() as s:
        probe_tcp("127.0.0.1", s.getsockname()[1], 2)


def test_probe_refused():
    from trex_gui.adapter.stl import probe_tcp

    with _listening_socket() as s:
        port = s.getsockname()[1]
    with pytest.raises(ConnectionFailedError, match="refused"):
        probe_tcp("127.0.0.1", port, 2)


def test_probe_unresolvable():
    from trex_gui.adapter.stl import probe_tcp

    with pytest.raises(ConnectionFailedError, match="resolve"):
        probe_tcp("no-such-host.invalid", 4501, 2)


def test_probe_timeout(monkeypatch):
    import socket

    from trex_gui.adapter import stl

    def boom(*a, **k):
        raise TimeoutError("timed out")

    monkeypatch.setattr(socket, "create_connection", boom)
    with pytest.raises(ApiTimeoutError, match="no response .* within 5 s"):
        stl.probe_tcp("10.255.255.1", 4501, 1)
