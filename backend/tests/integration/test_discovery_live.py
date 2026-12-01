"""LLDP/CDP discovery on a real TRex (#26): ports 0 and 1 are looped in the test image, so with
discovery on both, each must see the other via LLDP and CDP. Traffic keeps running in the
filtered service mode, and a reset (which removes captures and service mode) heals.
Needs TREX_SERVER and TREX_CLIENT_PATH."""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from trex_gui.adapter import ConnectionConfig, DiscoveryIdentity, ProfileRequest, StartRequest
from trex_gui.adapter.stl import STLAdapter

pytestmark = pytest.mark.integration

SERVER = os.environ.get("TREX_SERVER")
if not SERVER or not os.environ.get("TREX_CLIENT_PATH"):
    pytest.skip("TREX_SERVER / TREX_CLIENT_PATH not set", allow_module_level=True)

PROFILE = str(Path(__file__).resolve().parents[1] / "profiles" / "udp_simple.py")
ID = DiscoveryIdentity(system_name="IT Lab", port_names={0: "west", 1: "east"})


@pytest.fixture
def trex():
    a = STLAdapter()
    a.connect(ConnectionConfig(host=SERVER, username="it-discovery", sync_timeout=10))
    a.acquire([0, 1], force=True)
    a.reset([0, 1])
    yield a
    try:
        a.sync_discovery([], ID)
        a.reset([0, 1])
        a.release([0, 1])
    finally:
        a.disconnect()


def neighbors_seen(a: STLAdapter, timeout: float = 20.0) -> dict[int, list]:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        a.sync_discovery([0, 1], ID)
        ports = {p.port_id: p for p in a.get_ports()}
        got = {p: ports[p].neighbors for p in (0, 1)}
        if all(len(v) == 2 for v in got.values()):
            return got
        time.sleep(0.5)
    return got


def test_ports_discover_each_other_via_lldp_and_cdp(trex: STLAdapter):
    got = neighbors_seen(trex)
    by_proto = {p: {n.protocol: n for n in got[p]} for p in (0, 1)}
    assert set(by_proto[0]) == {"LLDP", "CDP"}, got
    lldp = by_proto[0]["LLDP"]
    assert (lldp.system_name, lldp.port_id, lldp.port_description) == (
        "IT Lab",
        "Port 1",
        "Port 1 (east)",
    )
    ports = {p.port_id: p for p in trex.get_ports()}
    assert lldp.chassis_id == ports[1].src_mac  # chassis = the peer port's MAC
    assert by_proto[1]["CDP"].port_id == "Port 0" and by_proto[1]["CDP"].platform == "TRex"
    assert ports[0].discovery and ports[0].discovery_active and ports[0].discovery_note is None


def test_traffic_runs_while_discovery_is_on_and_reset_heals(trex: STLAdapter):
    trex.sync_discovery([0, 1], ID)
    trex.load_profile(ProfileRequest(path=PROFILE, ports=[0], tunables={"pps": 200}))
    trex.start(StartRequest(ports=[0], mult="1"))
    time.sleep(2)
    assert trex.get_stats().ports[1].ipackets > 0  # filtered mode: data plane untouched
    trex.stop([0])
    # reset removes captures and service mode; the next sync sets both up again
    trex.reset([0, 1])
    assert neighbors_seen(trex)[0]


def test_switching_off_leaves_no_filtered_mode_behind(trex: STLAdapter):
    trex.sync_discovery([0, 1], ID)
    c = trex._client
    assert c.get_port(0).is_service_filtered_mode_on()
    trex.sync_discovery([], ID)
    assert not c.get_port(0).is_service_filtered_mode_on()
    ports = {p.port_id: p for p in trex.get_ports()}
    assert not ports[0].discovery and ports[0].neighbors == []
