"""End-to-end: bridge REST + WebSocket -> STLAdapter -> TRex server. Refs #4, #11."""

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
PROFILE = str(Path(__file__).resolve().parents[1] / "profiles" / "udp_simple.py")

if not SERVER or not os.environ.get("TREX_CLIENT_PATH"):
    pytest.skip("TREX_SERVER / TREX_CLIENT_PATH not set", allow_module_level=True)


def test_bridge_end_to_end():
    app = create_app(STLAdapter, BridgeSettings(stats_interval=0.5))
    with TestClient(app) as c:
        r = c.post("/api/session/connect", json={"host": SERVER, "username": "it-bridge"})
        assert r.status_code == 200, r.text
        assert r.json()["version"].startswith("v3.")
        try:
            assert c.post("/api/ports/reset", json={"ports": [0, 1]}).status_code == 204
            r = c.post("/api/traffic/profile", json={"path": PROFILE, "ports": [0]})
            assert r.status_code == 204, r.text
            r = c.post("/api/traffic/start", json={"ports": [0], "mult": "1"})
            assert r.status_code == 204, r.text

            with c.websocket_connect("/api/ws") as ws:
                assert ws.receive_json()["type"] == "hello"
                deadline = time.monotonic() + 60
                tx = 0
                while time.monotonic() < deadline and tx <= 0:
                    msg = ws.receive_json()
                    if msg["type"] == "stats":
                        tx = msg["data"]["ports"]["0"]["opackets"]
                assert tx > 0

            assert c.post("/api/traffic/stop", json={"ports": [0]}).status_code == 204
            ports = {p["port_id"]: p for p in c.get("/api/ports").json()}
            assert ports[0]["state"] == "streams" and ports[0]["owner"] == "it-bridge"
        finally:
            c.post("/api/ports/reset", json={"ports": [0, 1]})
            c.post("/api/ports/release", json={"ports": [0, 1]})
            c.post("/api/session/disconnect")
