"""Port groups on a real 4-port TRex (#21): per-port profile direction and two groups running
different profiles at the same time. Needs TREX_SERVER4="host:rpc:async" (the test image with
TREX_PORTS=4: loopback pairs 0<->1 and 2<->3) and TREX_CLIENT_PATH."""

from __future__ import annotations

import ipaddress
import os
import time
from pathlib import Path

import pytest

from trex_gui.adapter import ConnectionConfig, ProfileRequest, StartRequest
from trex_gui.adapter.stl import STLAdapter

pytestmark = pytest.mark.integration

SERVER4 = os.environ.get("TREX_SERVER4")
if not SERVER4 or not os.environ.get("TREX_CLIENT_PATH"):
    pytest.skip("TREX_SERVER4 / TREX_CLIENT_PATH not set", allow_module_level=True)

from trex_gui.adapter.trex_loader import trex_examples_dir  # noqa: E402

EXAMPLES = trex_examples_dir()
SIMPLE = str(Path(__file__).resolve().parents[1] / "profiles" / "udp_simple.py")


@pytest.fixture
def trex():
    host, rpc, asyn = SERVER4.split(":")
    a = STLAdapter()
    info = a.connect(
        ConnectionConfig(
            host=host,
            sync_port=int(rpc),
            async_port=int(asyn),
            username="it-groups",
            sync_timeout=10,
        )
    )
    assert info.port_count == 4
    a.reset([0, 1, 2, 3])
    yield a
    try:
        a.reset([0, 1, 2, 3])
        a.release([0, 1, 2, 3])
    finally:
        a.disconnect()


def fe_ranges(a: STLAdapter, port: int) -> dict[str, str]:
    """Field-engine IP start values of the port's first stream (imix sets them by direction)."""
    stream = next(iter(a._client.get_port(port).get_all_streams().values()))
    return {
        ins["name"]: str(ipaddress.ip_address(ins["min_value"]))
        for ins in stream.to_json()["vm"]["instructions"]
        if ins.get("type") == "flow_var"
    }


def wait_until(pred, timeout=30.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(0.5)
    return False


@pytest.mark.skipif(EXAMPLES is None, reason="no TRex examples next to the client")
def test_source_sends_forward_destination_reverse(trex: STLAdapter):
    imix = str(EXAMPLES / "imix.py")
    # default TRex pair 0 -> 1
    trex.load_profile(ProfileRequest(path=imix, ports=[0, 1], directions={0: 0, 1: 1}))
    assert fe_ranges(trex, 0) == {"src": "16.0.0.1", "dst": "48.0.0.1"}
    assert fe_ranges(trex, 1) == {"src": "48.0.0.1", "dst": "16.0.0.1"}
    # custom group 3 -> 2: the *source* (3) sends forward, whatever its port number
    trex.load_profile(ProfileRequest(path=imix, ports=[3, 2], directions={3: 0, 2: 1}))
    assert fe_ranges(trex, 3) == {"src": "16.0.0.1", "dst": "48.0.0.1"}
    assert fe_ranges(trex, 2) == {"src": "48.0.0.1", "dst": "16.0.0.1"}


@pytest.mark.skipif(EXAMPLES is None, reason="no TRex examples next to the client")
def test_two_groups_different_profiles_at_once(trex: STLAdapter):
    # group A: 0 -> 1, unidirectional, our UDP profile; group B: 2 <-> 3, both directions, IMIX
    trex.load_profile(
        ProfileRequest(path=SIMPLE, ports=[0], directions={0: 0}, tunables={"pps": 300})
    )
    trex.load_profile(
        ProfileRequest(path=str(EXAMPLES / "imix.py"), ports=[2, 3], directions={2: 0, 3: 1})
    )
    trex.start(StartRequest(ports=[0], mult="1"))
    trex.start(StartRequest(ports=[2, 3], mult="200pps"))
    assert wait_until(
        lambda: (
            all(trex.get_stats().ports[p].opackets > 0 for p in (0, 2, 3))
            and trex.get_stats().ports[1].ipackets > 0
        )
    )
    s = trex.get_stats()
    assert s.ports[1].opackets == 0  # A is unidirectional: the destination only receives
    assert s.ports[2].ipackets > 0 and s.ports[3].ipackets > 0  # B runs both ways
    states = {p.port_id: p.state.value for p in trex.get_ports()}
    assert states == {0: "transmitting", 1: "idle", 2: "transmitting", 3: "transmitting"}
    trex.stop([0, 2, 3])
