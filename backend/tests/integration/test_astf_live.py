"""ASTF end to end on a real TRex in ASTF mode (#8): the bridge picks the ASTF adapter on its
own, loads TRex's http_simple example, runs HTTP flows between the client (even) and server
(odd) ports, measures latency, changes the rate, stops and unloads.

Needs TREX_SERVER_ASTF="host:rpc:async" (test image started with --mode astf) and
TREX_CLIENT_PATH with the release's astf/ and avl/ folders (scripts export them)."""

from __future__ import annotations

import os
import time

import pytest
from fastapi.testclient import TestClient

from trex_gui.adapter.astf import ASTFAdapter
from trex_gui.adapter.stl import STLAdapter
from trex_gui.adapter.trex_loader import trex_examples_dir
from trex_gui.service.api import BridgeSettings, create_app

pytestmark = pytest.mark.integration

SERVER = os.environ.get("TREX_SERVER_ASTF")
if not SERVER or not os.environ.get("TREX_CLIENT_PATH"):
    pytest.skip("TREX_SERVER_ASTF / TREX_CLIENT_PATH not set", allow_module_level=True)

ASTF_DIR = trex_examples_dir(kind="astf")


@pytest.fixture
def bridge():
    app = create_app(STLAdapter, BridgeSettings(), {"ASTF": ASTFAdapter})
    with TestClient(app) as c:
        host, rpc, asyn = SERVER.split(":")
        sid = c.post(
            "/api/servers",
            json={
                "name": "IT ASTF",
                "host": host,
                "sync_port": int(rpc),
                "async_port": int(asyn),
                "username": "it-astf",
                "sync_timeout": 10,
            },
        ).json()["id"]
        r = c.post(f"/api/servers/{sid}/connect")
        assert r.status_code == 200, r.text
        assert r.json()["mode"] == "ASTF"  # STL first, then switched to ASTF by the bridge
        assert c.post(f"/api/servers/{sid}/ports/reset", json={"ports": [0, 1]}).status_code == 204
        yield c, sid
        c.post(f"/api/servers/{sid}/traffic/stop", json={"ports": [0, 1], "force": True})
        c.post(f"/api/servers/{sid}/ports/reset", json={"ports": [0, 1]})
        c.post(f"/api/servers/{sid}/ports/release", json={"ports": [0, 1]})
        c.post(f"/api/servers/{sid}/disconnect")


def wait_for(fn, timeout=60.0):
    end = time.monotonic() + timeout
    last = None
    while time.monotonic() < end:
        last = fn()
        if last:
            return last
        time.sleep(1)
    return last


@pytest.mark.skipif(ASTF_DIR is None, reason="no astf/ examples next to the client")
def test_http_flows_latency_update_stop(bridge):
    c, sid = bridge
    profile = str(ASTF_DIR / "http_simple.py")
    r = c.post(f"/api/servers/{sid}/traffic/profile", json={"path": profile, "ports": [0, 1]})
    assert r.status_code == 204, r.text
    r = c.post(f"/api/servers/{sid}/astf/start", json={"mult": 20, "latency_pps": 100})
    assert r.status_code == 204, r.text

    def flowing():
        s = c.get(f"/api/servers/{sid}/astf/stats").json()
        ok = s["client"]["connects"] > 0 and s["server"]["connects"] > 0
        return s if ok and s["latency"] and s["latency"][1]["rx_pkts"] > 0 else None

    s = wait_for(flowing)
    assert s, "no HTTP flows/latency seen"
    assert s["profile_state"] == "transmitting"
    assert s["client"]["tx_bytes"] > 0 and s["server"]["tx_bytes"] > 0
    ports = {p["port_id"]: p for p in c.get(f"/api/servers/{sid}/ports").json()}
    assert ports[0]["state"] == "transmitting" and ports[1]["state"] == "transmitting"
    stats = c.get(f"/api/servers/{sid}/stats").json()
    assert stats["ports"]["0"]["opackets"] > 0 and stats["ports"]["1"]["opackets"] > 0

    r = c.post(f"/api/servers/{sid}/traffic/update", json={"ports": [0, 1], "mult": "40"})
    assert r.status_code == 204, r.text
    r = c.post(f"/api/servers/{sid}/traffic/pause", json={"ports": [0, 1]})
    assert r.status_code == 409

    assert c.post(f"/api/servers/{sid}/traffic/stop", json={"ports": [0, 1]}).status_code == 204
    loaded = wait_for(
        lambda: c.get(f"/api/servers/{sid}/astf/stats").json()["profile_state"] == "loaded", 30
    )
    assert loaded
    r = c.post(f"/api/servers/{sid}/traffic/remove-streams", json={"ports": [0, 1]})
    assert r.status_code == 204, r.text
    assert c.get(f"/api/servers/{sid}/astf/stats").json()["profile_state"] == "idle"


def test_bad_profile_is_a_clear_error(bridge, tmp_path):
    c, sid = bridge
    bad = tmp_path / "not_astf.py"
    bad.write_text("def register():\n    raise ValueError('nope')\n", encoding="utf-8")
    r = c.post(f"/api/servers/{sid}/traffic/profile", json={"path": str(bad), "ports": [0, 1]})
    assert r.status_code == 422 and r.json()["code"] == "invalid_profile"
