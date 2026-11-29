"""TRex example profiles with the official client (#15, D-017). Needs only the TRex client
(TREX_CLIENT_PATH with stl/ examples), no server, so it runs on Linux, macOS and Windows.

Each example is loaded and compiled exactly as add_profile would (STLProfile.load + to_json,
which builds packets and compiles the field engine). This guards the scapy decision: TRex's
own patched scapy must be used; upstream scapy breaks ~half of the examples.
"""

from __future__ import annotations

import contextlib
import io
import os
from pathlib import Path

import pytest

pytestmark = pytest.mark.integration

if not os.environ.get("TREX_CLIENT_PATH"):
    pytest.skip("TREX_CLIENT_PATH not set", allow_module_level=True)

from trex_gui.adapter.trex_loader import load_stl_api, trex_examples_dir  # noqa: E402
from trex_gui.profiles import ProfileLibrary  # noqa: E402

EXAMPLES = trex_examples_dir()
if EXAMPLES is None:
    pytest.skip("TRex client has no stl/ examples next to it", allow_module_level=True)

# Not loadable as plain stream profiles in this environment (documented, D-017):
NOT_STREAM_PROFILES = {
    "imix_wlc.py": "needs required tunables --src/--dst and TRex's WLC plugin",
    "tpg_tags_conf.py": "a TPG tag configuration, not a stream profile",
}

CATALOG = ProfileLibrary([("TRex examples", EXAMPLES)]).scan()


def test_catalog_lists_all_examples():
    names = {p.name for p in CATALOG.profiles}
    assert len(names) >= 100, len(names)
    assert {"udp_1pkt_simple.py", "imix.py", "bench.py", "sample.pcap"} <= names
    bench = next(p for p in CATALOG.profiles if p.name == "bench.py")
    assert {"size", "vm"} <= {t.name for t in bench.tunables}


def test_trex_patched_scapy_is_used():
    load_stl_api()
    import scapy
    from scapy.packet import Packet

    assert "scapy-2.4.3" in Path(scapy.__file__).as_posix(), scapy.__file__
    assert hasattr(Packet, "dump_offsets"), "TRex's scapy fork (field engine support) required"


@pytest.mark.parametrize("profile", CATALOG.profiles, ids=lambda p: p.name)
def test_example_compiles(profile):
    load_stl_api()
    from trex.stl.trex_stl_streams import STLProfile

    if profile.name in NOT_STREAM_PROFILES:
        pytest.skip(NOT_STREAM_PROFILES[profile.name])
    with contextlib.redirect_stdout(io.StringIO()):  # some examples print their packets
        prof = STLProfile.load(profile.path)
        streams = prof.get_streams()
        assert streams, "no streams"
        for s in streams:
            s.to_json()
