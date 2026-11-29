"""e2e helper for #16: act as *another* TRex client (like the TRex console or a script):
take port 0, start a TRex example profile and leave it running and owned.

    python foreign_traffic.py <trex host>      (TREX_CLIENT_PATH must point to the client)
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "backend" / "src"))

from trex_gui.adapter import ConnectionConfig, ProfileRequest, StartRequest  # noqa: E402
from trex_gui.adapter.stl import STLAdapter  # noqa: E402
from trex_gui.adapter.trex_loader import trex_examples_dir  # noqa: E402

a = STLAdapter()
a.connect(ConnectionConfig(host=sys.argv[1], username="e2e-console", sync_timeout=10))
a.acquire([0], force=True)
a.remove_all_streams([0])
a.load_profile(ProfileRequest(path=str(trex_examples_dir() / "udp_1pkt_simple.py"), ports=[0]))
a.start(StartRequest(ports=[0], mult="100pps"))
a.disconnect(stop_traffic=False, release_ports=False)  # traffic keeps running, port stays owned
print("started foreign traffic on port 0 as e2e-console")
