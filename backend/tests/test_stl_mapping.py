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
        (TRexError("port(s) [0]: must be acquired"), PortNotAcquiredError),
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


# --- pg_id stats (#9): sample shape recorded from TRex v3.08 (keys are ints in Python) --
PGID_RAW = {
    "ver_id": {7: 0, 8: 1},
    "latency": {
        "global": {"old_flow": 0, "bad_hdr": 0},
        8: {
            "err_cntrs": {
                "dropped": 2,
                "out_of_order": 1,
                "dup": 0,
                "seq_too_high": 1,
                "seq_too_low": 1,
            },
            "latency": {
                "jitter": 728,
                "average": 644.0,
                "total_max": 9285,
                "total_min": 37,
                "last_max": 2200,
                "histogram": {"10": 1, "100": 217, "1000": 415, "20": 3},
            },
        },
    },
    "flow_stats": {
        "global": {"rx_err": {0: 0, 1: 0}, "tx_err": {0: 0, 1: 3}},
        7: {
            "rx_pkts": {0: 0, 1: 2023, "total": 2023},
            "tx_pkts": {0: 2023, 1: 0, "total": 2023},
            "tx_bytes": {0: 173978, 1: 0, "total": 173978},
            "tx_pps": {0: 499.46, 1: 0.0, "total": 499.46},
            "rx_bps_l1": {0: 0.0, 1: 423880.94, "total": 423880.94},
        },
    },
}


def test_map_pgid_stats():
    from trex_gui.adapter.stl import map_pgid_stats

    s = map_pgid_stats(PGID_RAW)
    assert [f.pg_id for f in s.flow] == [7]
    f = s.flow[0]
    assert (f.tx_pkts, f.rx_pkts, f.tx_bytes) == (2023, 2023, 173978)
    assert f.tx_pps == pytest.approx(499.46) and f.rx_bps_l1 == pytest.approx(423880.94)
    assert f.rx_bytes == 0  # missing key -> 0
    (lat,) = s.latency
    assert lat.pg_id == 8 and lat.average == 644.0 and lat.total_min == 37
    assert (lat.dropped, lat.out_of_order, lat.seq_too_high) == (2, 1, 1)
    assert list(lat.histogram.items()) == [(10, 1), (20, 3), (100, 217), (1000, 415)]
    assert s.flow_tx_err == 3 and s.latency_old_flow == 0


def test_map_pgid_stats_empty():
    from trex_gui.adapter.stl import map_pgid_stats

    s = map_pgid_stats({})
    assert s.flow == [] and s.latency == []


def test_connect_without_client_is_typed_error(monkeypatch, tmp_path):
    from trex_gui.adapter import ClientNotFoundError, ConnectionConfig
    from trex_gui.adapter.stl import STLAdapter

    monkeypatch.delenv("TREX_CLIENT_PATH", raising=False)
    with pytest.raises(ClientNotFoundError, match="TREX_CLIENT_PATH"):
        STLAdapter().connect(ConnectionConfig())
    with pytest.raises(ClientNotFoundError, match="no TRex client"):
        STLAdapter(client_path=tmp_path).connect(ConnectionConfig())


class _FakeProfile:
    def __init__(self, direction, port_id):
        self.direction, self.port_id = direction, port_id

    def get_streams(self):
        return [f"stream(d={self.direction},p={self.port_id})"]


def _adapter_with(monkeypatch, tmp_path, load):
    """STLAdapter on a stub client; STLProfile.load replaced by ``load``."""
    from types import SimpleNamespace

    from trex_gui.adapter import stl as stl_mod

    added = []
    client = SimpleNamespace(
        is_connected=lambda: True,
        add_streams=lambda streams, ports: added.append((ports[0], streams)),
    )
    monkeypatch.setattr(
        stl_mod, "load_stl_api", lambda *_: SimpleNamespace(STLProfile=SimpleNamespace(load=load))
    )
    a = stl_mod.STLAdapter()
    a._client = client
    prof = tmp_path / "p.py"
    prof.write_text("def register():\n    pass\n", encoding="utf-8")
    return a, str(prof), added


def test_profile_loaded_per_port_with_direction(monkeypatch, tmp_path):
    """#21: like the TRex console, each port gets its own streams with direction/port_id."""
    from trex_gui.adapter import ProfileRequest

    calls = []

    def load(path, direction, port_id, **tunables):
        calls.append((direction, port_id, tunables))
        return _FakeProfile(direction, port_id)

    a, path, added = _adapter_with(monkeypatch, tmp_path, load)
    # default: TRex console rule direction = port_id % 2
    a.load_profile(ProfileRequest(path=path, ports=[2, 3], tunables={"pps": 5}))
    assert calls == [(0, 2, {"pps": 5}), (1, 3, {"pps": 5})]
    assert added == [(2, ["stream(d=0,p=2)"]), (3, ["stream(d=1,p=3)"])]
    # port group 1 -> 2: source sends forward (0), destination reverse (1)
    calls.clear()
    a.load_profile(ProfileRequest(path=path, ports=[1, 2], directions={1: 0, 2: 1}))
    assert [(d, p) for d, p, _ in calls] == [(0, 1), (1, 2)]


def test_no_half_loaded_group_when_one_port_fails(monkeypatch, tmp_path):
    from trex_gui.adapter import InvalidProfileError, ProfileRequest

    def load(path, direction, port_id, **tunables):
        return None if port_id == 1 else _FakeProfile(direction, port_id)  # argparse failed

    a, path, added = _adapter_with(monkeypatch, tmp_path, load)
    with pytest.raises(InvalidProfileError, match="rejected its tunables"):
        a.load_profile(ProfileRequest(path=path, ports=[0, 1]))
    assert added == []  # nothing added to port 0 either


def test_profile_that_exits_is_invalid_profile_not_systemexit(monkeypatch, tmp_path):
    """Profiles may call argparse on missing tunables (sys.exit): never kill the bridge."""
    from trex_gui.adapter import InvalidProfileError, ProfileRequest

    def load(*a, **k):
        raise SystemExit(2)

    a, path, _ = _adapter_with(monkeypatch, tmp_path, load)
    with pytest.raises(InvalidProfileError, match="exited"):
        a.load_profile(ProfileRequest(path=path, ports=[0]))
