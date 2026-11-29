"""End-to-end: bridge REST + WebSocket -> STLAdapter -> TRex, with **two** servers connected
at the same time (central dashboard, #18). Refs #4, #11, #18.

TREX_SERVER: first TRex host (RPC 4501). TREX_SERVER2 (optional) "host:rpc:async" for a
second TRex; without it the second entry uses the same server under another user name.
"""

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
SERVER2 = os.environ.get("TREX_SERVER2")
PROFILE = str(Path(__file__).resolve().parents[1] / "profiles" / "udp_simple.py")

if not SERVER or not os.environ.get("TREX_CLIENT_PATH"):
    pytest.skip("TREX_SERVER / TREX_CLIENT_PATH not set", allow_module_level=True)


def second_server() -> dict:
    if SERVER2:
        host, rpc, asyn = SERVER2.split(":")
        return {"host": host, "sync_port": int(rpc), "async_port": int(asyn)}
    return {"host": SERVER}


def test_two_servers_at_once_end_to_end(tmp_path):
    app = create_app(
        STLAdapter, BridgeSettings(stats_interval=0.5, servers_file=tmp_path / "servers.json")
    )
    with TestClient(app) as c:
        entries = [
            {"name": "TRex A", "host": SERVER, "username": "it-bridge-a", "sync_timeout": 10},
            {"name": "TRex B", "username": "it-bridge-b", "sync_timeout": 10, **second_server()},
        ]
        ids = []
        for e in entries:
            r = c.post("/api/servers", json=e)
            assert r.status_code == 201, r.text
            ids.append(r.json()["id"])
        for sid in ids:
            r = c.post(f"/api/servers/{sid}/connect")
            assert r.status_code == 200, r.text
            assert r.json()["version"].startswith("v3.")
        assert all(s["connected"] and s["last_connected_at"] for s in c.get("/api/servers").json())

        a, b = ids
        try:
            for sid in ids:
                assert (
                    c.post(f"/api/servers/{sid}/ports/reset", json={"ports": [0, 1]}).status_code
                    == 204
                )
            # traffic only on A
            r = c.post(f"/api/servers/{a}/traffic/profile", json={"path": PROFILE, "ports": [0]})
            assert r.status_code == 204, r.text
            r = c.post(f"/api/servers/{a}/traffic/start", json={"ports": [0], "mult": "1"})
            assert r.status_code == 204, r.text

            with c.websocket_connect("/api/ws") as ws:
                deadline = time.monotonic() + 60
                tx: dict[str, int] = {}
                while time.monotonic() < deadline and not (tx.get(a, 0) > 0 and b in tx):
                    msg = ws.receive_json()
                    if msg["type"] == "stats":
                        tx[msg["server"]] = msg["data"]["ports"]["0"]["opackets"]
                assert tx.get(a, 0) > 0, tx  # A transmits
                assert b in tx  # B is polled at the same time
            if SERVER2:
                assert tx[b] == 0  # a different TRex: untouched by A's traffic

            assert c.post(f"/api/servers/{a}/traffic/stop", json={"ports": [0]}).status_code == 204
            ports = {p["port_id"]: p for p in c.get(f"/api/servers/{a}/ports").json()}
            assert ports[0]["state"] == "streams" and ports[0]["owner"] == "it-bridge-a"
        finally:
            for sid in ids:
                c.post(f"/api/servers/{sid}/ports/reset", json={"ports": [0, 1]})
                c.post(f"/api/servers/{sid}/ports/release", json={"ports": [0, 1]})
                c.post(f"/api/servers/{sid}/disconnect")
