"""Test report against a real TRex (#31): record a run with flow + latency streams (pg_id),
stop, check the report. The Docker test image's memif link can't be "unplugged" (TRex accepts
link_up=False there but traffic keeps flowing), so outage detection itself is covered by the
simulated cable pull in tests/test_reports_api.py.
Needs TREX_SERVER (host or host:rpc:async) and TREX_CLIENT_PATH."""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from trex_gui.adapter.stl import STLAdapter
from trex_gui.service.api import BridgeSettings, create_app

pytestmark = pytest.mark.integration

SERVER = os.environ.get("TREX_SERVER")
if not SERVER or not os.environ.get("TREX_CLIENT_PATH"):
    pytest.skip("TREX_SERVER / TREX_CLIENT_PATH not set", allow_module_level=True)

PGID_PROFILE = str(Path(__file__).resolve().parents[1] / "profiles" / "udp_pgid.py")


def test_recorded_run_gives_a_clean_report(tmp_path):
    host, *ports = SERVER.split(":")
    rpc, asyn = (int(ports[0]), int(ports[1])) if ports else (4501, 4500)
    app = create_app(STLAdapter, BridgeSettings(stats_interval=1, reports_dir=tmp_path))
    with TestClient(app) as c:
        sid = c.post(
            "/api/servers",
            json={
                "name": "IT report",
                "host": host,
                "sync_port": rpc,
                "async_port": asyn,
                "username": "it-report",
                "sync_timeout": 10,
            },
        ).json()["id"]
        assert c.post(f"/api/servers/{sid}/connect").status_code == 200
        c.post(f"/api/servers/{sid}/ports/acquire", json={"ports": [0, 1], "force": True})
        c.post(f"/api/servers/{sid}/ports/reset", json={"ports": [0, 1]})
        try:
            r = c.post(f"/api/servers/{sid}/recording", json={"title": "IT clean run"})
            assert r.status_code == 201, r.text
            r = c.post(
                f"/api/servers/{sid}/traffic/profile",
                json={
                    "path": PGID_PROFILE,
                    "ports": [0],
                    "directions": {"0": 0},
                    "tunables": {"pps": 500},
                },
            )
            assert r.status_code == 204, r.text
            c.post(f"/api/servers/{sid}/traffic/start", json={"ports": [0], "mult": "1"})
            time.sleep(8)  # the bridge samples every second without a browser (#31)
            c.post(f"/api/servers/{sid}/traffic/stop", json={"ports": [0]})
            time.sleep(2)
            r = c.post(f"/api/servers/{sid}/recording/stop")
            assert r.status_code == 200, r.text
            info = r.json()
        finally:
            c.post(f"/api/servers/{sid}/ports/reset", json={"ports": [0, 1]})
            c.post(f"/api/servers/{sid}/ports/release", json={"ports": [0, 1]})
            c.post(f"/api/servers/{sid}/disconnect")

        assert info["outages"] == 0, info  # loopback: nothing lost
        rec = app.state.reports.recording(info["id"])
        assert len(rec.samples) >= 6
        assert [a.text for a in rec.actions][:2] == [
            "Loaded profile udp_pgid.py",
            "Started traffic",
        ]
        from trex_gui.reports.analysis import analyze

        a = analyze(rec)
        (d,) = [x for x in a.directions if x.tx_port == 0]
        assert d.tx_packets > 2000 and d.lost_packets < d.tx_packets * 0.001
        streams = {s.pg_id: s for s in a.streams}
        assert {7, 8} <= set(streams)  # flow stats stream + latency stream of the profile
        assert streams[8].latency_max_us and streams[8].latency_max_us > 0
        pdf = c.get(f"/api/reports/{info['id']}/pdf")
        assert pdf.status_code == 200 and pdf.content[:5] == b"%PDF-"
