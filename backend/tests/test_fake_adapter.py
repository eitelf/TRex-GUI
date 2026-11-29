import pytest

from trex_gui.adapter import (
    ConnectionConfig,
    ConnectionFailedError,
    FakeTrexAdapter,
    InvalidProfileError,
    InvalidStateError,
    NotConnectedError,
    PortNotAcquiredError,
    PortOwnedError,
    PortState,
    ProfileRequest,
    StartRequest,
)
from trex_gui.adapter.fake import BASE_PPS, parse_mult


class Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def trex(clock: Clock) -> FakeTrexAdapter:
    a = FakeTrexAdapter(port_count=2, clock=clock)
    a.connect(ConnectionConfig(username="alice"))
    return a


def ports_by_id(a: FakeTrexAdapter):
    return {p.port_id: p for p in a.get_ports()}


def test_requires_connection():
    a = FakeTrexAdapter()
    assert not a.is_connected()
    with pytest.raises(NotConnectedError):
        a.get_ports()


def test_unreachable_server():
    with pytest.raises(ConnectionFailedError):
        FakeTrexAdapter(reachable=False).connect(ConnectionConfig())


def test_server_info(trex: FakeTrexAdapter):
    info = trex.get_server_info()
    assert info.port_count == 2
    assert info.mode == "STL"


def test_acquire_release(trex: FakeTrexAdapter):
    trex.acquire([0, 1])
    p = ports_by_id(trex)
    assert p[0].acquired and p[0].owner == "alice"
    trex.release([1])
    assert not ports_by_id(trex)[1].acquired


def test_foreign_owner_needs_force(clock: Clock):
    a = FakeTrexAdapter(clock=clock, foreign_owners={0: "bob"})
    a.connect(ConnectionConfig(username="alice"))
    with pytest.raises(PortOwnedError):
        a.acquire([0])
    a.acquire([0], force=True)
    assert ports_by_id(a)[0].owner == "alice"


def test_traffic_commands_need_acquired_ports(trex: FakeTrexAdapter):
    with pytest.raises(PortNotAcquiredError):
        trex.load_profile(ProfileRequest(path="udp_1pkt.py", ports=[0]))
    with pytest.raises(PortNotAcquiredError):
        trex.start(StartRequest(ports=[0]))


def test_invalid_profile_type(trex: FakeTrexAdapter):
    trex.acquire([0])
    with pytest.raises(InvalidProfileError):
        trex.load_profile(ProfileRequest(path="profile.exe", ports=[0]))


def test_start_without_streams_fails(trex: FakeTrexAdapter):
    trex.acquire([0])
    with pytest.raises(InvalidStateError):
        trex.start(StartRequest(ports=[0]))


def test_full_lifecycle_and_loopback_counters(trex: FakeTrexAdapter, clock: Clock):
    trex.acquire([0, 1])
    trex.load_profile(ProfileRequest(path="udp_1pkt.py", ports=[0]))
    assert ports_by_id(trex)[0].state is PortState.STREAMS

    trex.start(StartRequest(ports=[0], mult="2"))
    assert ports_by_id(trex)[0].state is PortState.TRANSMITTING
    clock.t += 10
    s = trex.get_stats()
    assert s.ports[0].opackets == int(2 * BASE_PPS * 10)
    assert s.ports[1].ipackets == s.ports[0].opackets  # 0 <-> 1 loopback
    assert s.ports[0].tx_pps == 2 * BASE_PPS
    assert s.total.opackets == s.ports[0].opackets

    trex.pause([0])
    clock.t += 10
    assert trex.get_stats().ports[0].opackets == int(2 * BASE_PPS * 10)  # no growth when paused
    trex.resume([0])
    trex.update([0], "4")
    clock.t += 1
    assert trex.get_stats().ports[0].opackets == int(2 * BASE_PPS * 10 + 4 * BASE_PPS)

    trex.stop([0])
    assert ports_by_id(trex)[0].state is PortState.STREAMS
    trex.clear_stats()
    assert trex.get_stats().ports[0].opackets == 0
    trex.remove_all_streams([0])
    assert ports_by_id(trex)[0].state is PortState.IDLE


def test_duration_auto_stops(trex: FakeTrexAdapter, clock: Clock):
    trex.acquire([0])
    trex.load_profile(ProfileRequest(path="udp_1pkt.py", ports=[0]))
    trex.start(StartRequest(ports=[0], duration=5))
    clock.t += 60
    s = trex.get_stats()
    assert s.ports[0].opackets == int(BASE_PPS * 5)
    assert ports_by_id(trex)[0].state is PortState.STREAMS
    assert any("job done" in e.message for e in trex.pop_events())


def test_cannot_release_while_transmitting(trex: FakeTrexAdapter):
    trex.acquire([0])
    trex.load_profile(ProfileRequest(path="udp_1pkt.py", ports=[0]))
    trex.start(StartRequest(ports=[0]))
    with pytest.raises(InvalidStateError):
        trex.release([0])


def test_reset_and_disconnect(trex: FakeTrexAdapter):
    trex.acquire([0])
    trex.load_profile(ProfileRequest(path="udp_1pkt.py", ports=[0]))
    trex.start(StartRequest(ports=[0]))
    trex.reset([0])
    p = ports_by_id(trex)[0]
    assert p.state is PortState.IDLE and p.stream_count == 0 and p.acquired
    trex.disconnect()
    assert not trex.is_connected()


def test_service_mode(trex: FakeTrexAdapter):
    trex.acquire([1])
    trex.set_service_mode([1], True)
    assert ports_by_id(trex)[1].service_mode


def test_events_are_popped_once(trex: FakeTrexAdapter):
    assert trex.pop_events()
    assert trex.pop_events() == []


@pytest.mark.parametrize(
    ("mult", "expected"),
    [
        ("1", BASE_PPS),
        ("2.5", 2.5 * BASE_PPS),
        ("10kpps", 10_000),
        ("1mpps", 1_000_000),
        ("100%", 10e9 / (84 * 8)),
        ("1gbps", 1e9 / (84 * 8)),
    ],
)
def test_parse_mult(mult: str, expected: float):
    assert parse_mult(mult, 10.0) == pytest.approx(expected)


def test_parse_mult_invalid():
    with pytest.raises(InvalidStateError):
        parse_mult("fast", 10.0)


def test_pgid_stats_only_for_pgid_profiles(trex: FakeTrexAdapter, clock: Clock):
    trex.acquire([0, 1])
    trex.load_profile(ProfileRequest(path="udp_1pkt.py", ports=[0]))
    assert trex.get_pgid_stats().flow == []
    trex.remove_all_streams([0])
    trex.load_profile(ProfileRequest(path="udp_pgid.py", ports=[0]))
    trex.start(StartRequest(ports=[0], mult="2"))
    clock.t += 10
    s = trex.get_pgid_stats()
    assert [f.pg_id for f in s.flow] == [7, 8] and s.latency[0].pg_id == 8
    assert s.flow[0].tx_pkts == int(2 * BASE_PPS * 10 / 2)
    assert s.latency[0].average > 0 and sum(s.latency[0].histogram.values()) > 0


def test_stop_foreign_traffic_needs_force_then_releases(trex: FakeTrexAdapter, clock: Clock):
    trex.simulate_foreign_traffic(1, owner="console", mult="2")
    p1 = ports_by_id(trex)[1]
    assert p1.state is PortState.TRANSMITTING and p1.owner == "console" and not p1.acquired
    with pytest.raises(PortNotAcquiredError):
        trex.stop([1])
    trex.stop([1], force=True)
    p1 = ports_by_id(trex)[1]
    assert p1.state is PortState.STREAMS and p1.owner is None  # taken over, stopped, released


def test_force_stop_keeps_own_ports_acquired(trex: FakeTrexAdapter):
    trex.acquire([0])
    trex.load_profile(ProfileRequest(path="udp.py", ports=[0]))
    trex.start(StartRequest(ports=[0]))
    trex.simulate_foreign_traffic(1)
    trex.stop([0, 1], force=True)
    p = ports_by_id(trex)
    assert p[0].acquired and p[0].state is PortState.STREAMS
    assert p[1].owner is None and p[1].state is PortState.STREAMS


def test_profile_directions_recorded(trex: FakeTrexAdapter):
    trex.acquire([0, 1])
    trex.load_profile(ProfileRequest(path="imix.py", ports=[0, 1], directions={0: 1, 1: 0}))
    assert (trex._ports[0].direction, trex._ports[1].direction) == (1, 0)
    trex.remove_all_streams([0, 1])
    trex.load_profile(ProfileRequest(path="imix.py", ports=[0, 1]))  # console rule
    assert (trex._ports[0].direction, trex._ports[1].direction) == (0, 1)
