"""Start/stop TRex through the real trex_daemon_server (#30): the server is saved while TRex
is down, started in STL, stopped, started in ASTF, stopped. Needs TREX_DAEMON=
"host:daemon_port:rpc:async" (test image started with --daemon) and TREX_CLIENT_PATH with
the daemon client (stf/)."""

from __future__ import annotations

import os

import pytest
from fastapi.testclient import TestClient

from trex_gui.adapter.astf import ASTFAdapter
from trex_gui.adapter.daemon import OfficialDaemon
from trex_gui.adapter.stl import STLAdapter
from trex_gui.service.api import BridgeSettings, create_app

pytestmark = pytest.mark.integration

DAEMON = os.environ.get("TREX_DAEMON")
if not DAEMON or not os.environ.get("TREX_CLIENT_PATH"):
    pytest.skip("TREX_DAEMON / TREX_CLIENT_PATH not set", allow_module_level=True)


@pytest.fixture
def bridge():
    host, dport, rpc, asyn = DAEMON.split(":")
    app = create_app(
        STLAdapter,
        BridgeSettings(),
        {"ASTF": ASTFAdapter},
        lambda h, s, u: OfficialDaemon(h, s, u, timeout=30),
    )
    with TestClient(app) as c:
        r = c.post(
            "/api/servers",
            json={
                "name": "IT daemon",
                "host": host,
                "sync_port": int(rpc),
                "async_port": int(asyn),
                "username": "it-daemon",
                "sync_timeout": 10,
                "daemon": {
                    "port": int(dport),
                    "mode": "STL",
                    "cfg": "/etc/trex_cfg.yaml",
                    "cores": 1,
                    "software": True,
                },
            },
        )
        assert r.status_code == 201, r.text
        sid = r.json()["id"]
        if c.get(f"/api/servers/{sid}/daemon").json()["running"]:  # left over from a run
            c.post(f"/api/servers/{sid}/daemon/stop")
        yield c, sid
        c.post(f"/api/servers/{sid}/daemon/stop")


def test_stopped_start_stl_stop_start_astf(bridge):
    c, sid = bridge
    st = c.get(f"/api/servers/{sid}/daemon").json()
    assert st["reachable"] and not st["running"] and st["version"] == "v3.08"
    assert c.post(f"/api/servers/{sid}/connect").status_code >= 400  # TRex is down

    r = c.post(f"/api/servers/{sid}/daemon/start", json={"mode": "STL"})
    assert r.status_code == 200, r.text
    s = r.json()
    assert s["connected"] and s["info"]["mode"] == "STL"
    assert s["daemon_status"]["running"] and s["daemon_status"]["mode"] == "STL"
    assert "--software" in s["daemon_status"]["command"]
    ports = c.get(f"/api/servers/{sid}/ports").json()
    assert len(ports) == 2

    r = c.post(f"/api/servers/{sid}/daemon/stop")
    assert r.status_code == 200, r.text
    assert not r.json()["connected"] and not r.json()["daemon_status"]["running"]

    r = c.post(f"/api/servers/{sid}/daemon/start", json={"mode": "ASTF"})
    assert r.status_code == 200, r.text
    s = r.json()
    assert s["connected"] and s["info"]["mode"] == "ASTF"  # mode picked on connect (#8)
    assert c.get(f"/api/servers/{sid}/astf/stats").status_code == 200
    assert "TRex" in c.get(f"/api/servers/{sid}/daemon/log").json()["log"]

    r = c.post(f"/api/servers/{sid}/daemon/start", json={"mode": "STL"})
    assert r.status_code == 502 and "already running" in r.json()["message"]
