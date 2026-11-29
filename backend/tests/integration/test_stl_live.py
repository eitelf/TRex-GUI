"""Integration tests against a real TRex server (e.g. the Docker image in docker/trex-server).

Run with:  TREX_SERVER=127.0.0.1 TREX_CLIENT_PATH=<trex release dir> pytest -m integration
Ports 0 and 1 must be looped back to each other (the Docker image does this with memif).
"""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from trex_gui.adapter import (
    ConnectionConfig,
    ConnectionFailedError,
    InvalidProfileError,
    PortNotAcquiredError,
    PortOwnedError,
    PortState,
    ProfileRequest,
    StartRequest,
)
from trex_gui.adapter.stl import STLAdapter

pytestmark = pytest.mark.integration

SERVER = os.environ.get("TREX_SERVER")
PROFILE = str(Path(__file__).resolve().parents[1] / "profiles" / "udp_simple.py")

if not SERVER or not os.environ.get("TREX_CLIENT_PATH"):
    pytest.skip("TREX_SERVER / TREX_CLIENT_PATH not set", allow_module_level=True)


def cfg(user: str = "it-alice", **kw) -> ConnectionConfig:
    return ConnectionConfig(host=SERVER, username=user, **kw)


@pytest.fixture
def trex():
    a = STLAdapter()
    a.connect(cfg())
    a.reset([0, 1])
    yield a
    try:
        a.reset([0, 1])
        a.release([0, 1])
    finally:
        a.disconnect()


def ports(a: STLAdapter):
    return {p.port_id: p for p in a.get_ports()}


def wait_until(pred, timeout: float = 60.0, step: float = 0.5):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(step)
    return False


def test_server_info(trex: STLAdapter):
    info = trex.get_server_info()
    assert info.version.startswith("v3.")
    assert info.mode == "STL"
    assert info.port_count >= 2


def test_ports_view(trex: STLAdapter):
    p = ports(trex)
    assert p[0].acquired and p[0].owner == "it-alice"
    assert p[0].state is PortState.IDLE


def test_full_traffic_lifecycle(trex: STLAdapter):
    trex.load_profile(ProfileRequest(path=PROFILE, ports=[0], tunables={"pps": 1000}))
    assert ports(trex)[0].stream_count == 1
    assert ports(trex)[0].state is PortState.STREAMS

    trex.start(StartRequest(ports=[0], mult="1"))
    assert ports(trex)[0].state is PortState.TRANSMITTING
    assert wait_until(lambda: trex.get_stats().ports[0].opackets > 500)

    trex.pause([0])
    assert ports(trex)[0].state is PortState.PAUSED
    trex.resume([0])
    trex.update([0], "2")
    trex.stop([0])
    assert ports(trex)[0].state is PortState.STREAMS

    s = trex.get_stats()
    assert s.ports[0].opackets > 0
    assert wait_until(lambda: trex.get_stats().ports[1].ipackets > 0, timeout=10)  # loopback

    trex.clear_stats()
    assert trex.get_stats().ports[0].opackets == 0
    trex.remove_all_streams([0])
    assert ports(trex)[0].stream_count == 0


def test_duration_and_events(trex: STLAdapter):
    trex.load_profile(ProfileRequest(path=PROFILE, ports=[0]))
    trex.pop_events()
    trex.start(StartRequest(ports=[0], duration=2))
    assert wait_until(lambda: ports(trex)[0].state is PortState.STREAMS, timeout=60)
    assert wait_until(lambda: any(trex.pop_events()), timeout=10)


def test_invalid_profile(trex: STLAdapter, tmp_path: Path):
    with pytest.raises(InvalidProfileError):
        trex.load_profile(ProfileRequest(path=str(tmp_path / "missing.py"), ports=[0]))
    bad = tmp_path / "bad.py"
    bad.write_text("this is not python\n", encoding="utf-8")
    with pytest.raises(InvalidProfileError):
        trex.load_profile(ProfileRequest(path=str(bad), ports=[0]))


def test_ownership_between_sessions(trex: STLAdapter):
    bob = STLAdapter()
    bob.connect(cfg("it-bob"))
    try:
        with pytest.raises(PortOwnedError):
            bob.acquire([0])
        with pytest.raises(PortNotAcquiredError):
            bob.start(StartRequest(ports=[0]))
    finally:
        bob.disconnect(stop_traffic=False, release_ports=False)


def test_connection_refused():
    with pytest.raises(ConnectionFailedError):
        STLAdapter().connect(ConnectionConfig(host=SERVER, sync_port=4999, sync_timeout=2))


PGID_PROFILE = str(Path(__file__).resolve().parents[1] / "profiles" / "udp_pgid.py")


def test_pgid_flow_and_latency_stats(trex: STLAdapter):
    assert trex.get_pgid_stats().flow == []
    trex.load_profile(ProfileRequest(path=PGID_PROFILE, ports=[0], tunables={"pps": 500}))
    trex.start(StartRequest(ports=[0]))

    def ready():
        s = trex.get_pgid_stats()
        # total_max is only filled after the first sampling window
        return s.flow and s.latency and s.latency[0].total_max > 0 and s.flow[0].rx_pkts > 0

    assert wait_until(ready, timeout=60)
    s = trex.get_pgid_stats()
    assert {f.pg_id for f in s.flow} == {7, 8}
    assert s.latency[0].pg_id == 8 and s.latency[0].total_max >= s.latency[0].total_min > 0
    trex.stop([0])


@pytest.mark.parametrize(
    "example",
    ["udp_1pkt_simple.py", "imix.py", "udp_1pkt_range_clients.py", "udp_64B_no_crc.pcap"],
)
def test_trex_examples_load_and_transmit(trex: STLAdapter, example: str):
    """Plain, IMIX, field-engine and pcap examples from the TRex release (#15, D-017)."""
    from trex_gui.adapter.trex_loader import trex_examples_dir

    examples = trex_examples_dir()
    if examples is None:
        pytest.skip("no stl/ examples next to the TRex client")
    trex.load_profile(ProfileRequest(path=str(examples / example), ports=[0]))
    assert ports(trex)[0].stream_count >= 1
    trex.start(StartRequest(ports=[0], mult="100pps"))
    assert wait_until(lambda: trex.get_stats().ports[0].opackets > 0, timeout=30)
    trex.stop([0])
    trex.remove_all_streams([0])


def test_stop_traffic_started_by_another_session(trex: STLAdapter):
    """#16: a GUI session can stop traffic another client started (verified TRex behaviour:
    stop needs ownership, so the adapter takes over, stops and releases)."""
    other = STLAdapter()
    other.connect(cfg("it-console"))
    try:
        trex.release([0, 1])
        other.acquire([0], force=True)
        other.load_profile(ProfileRequest(path=PROFILE, ports=[0]))
        other.start(StartRequest(ports=[0], mult="100pps"))
        assert wait_until(lambda: ports(trex)[0].state is PortState.TRANSMITTING, timeout=10)
        assert ports(trex)[0].owner == "it-console" and not ports(trex)[0].acquired
        with pytest.raises(PortNotAcquiredError):
            trex.stop([0])
        trex.stop([0], force=True)
        assert wait_until(lambda: ports(trex)[0].state is PortState.STREAMS, timeout=10)
        assert ports(trex)[0].owner is None
    finally:
        other.disconnect(stop_traffic=False, release_ports=False)
        trex.acquire([0, 1], force=True)
