"""Bridge API tests using the fake adapter (no TRex server needed). Refs #4."""

from __future__ import annotations

import threading

import pytest
from fastapi.testclient import TestClient

from trex_gui.adapter import FakeTrexAdapter
from trex_gui.service.api import BridgeSettings, create_app, is_loopback


class RecordingFake(FakeTrexAdapter):
    """Records which thread executes each adapter call."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.threads: set[str] = set()

    def __getattribute__(self, name):
        attr = super().__getattribute__(name)
        if callable(attr) and not name.startswith("_") and name != "threads":

            def wrapped(*a, **k):
                object.__getattribute__(self, "threads").add(threading.current_thread().name)
                return attr(*a, **k)

            return wrapped
        return attr


@pytest.fixture
def fake() -> RecordingFake:
    return RecordingFake(port_count=2)


@pytest.fixture
def client(fake):
    app = create_app(lambda: fake, BridgeSettings(stats_interval=0.05))
    with TestClient(app) as c:
        yield c


def connect(c: TestClient):
    r = c.post("/api/session/connect", json={"host": "127.0.0.1", "username": "ui"})
    assert r.status_code == 200, r.text
    return r.json()


def test_openapi_schema_served(client):
    r = client.get("/api/openapi.json")
    assert r.status_code == 200
    paths = r.json()["paths"]
    assert "/api/session/connect" in paths and "/api/traffic/start" in paths


def test_not_connected_is_409(client):
    r = client.get("/api/ports")
    assert r.status_code == 409
    assert r.json()["code"] == "not_connected"


def test_connect_and_session_state(client):
    info = connect(client)
    assert info["port_count"] == 2
    s = client.get("/api/session").json()
    assert s["connected"] and s["config"]["username"] == "ui"
    assert client.post("/api/session/disconnect").status_code == 204
    assert client.get("/api/session").json()["connected"] is False


def test_traffic_flow_over_rest(client):
    connect(client)
    assert client.post("/api/ports/acquire", json={"ports": [0, 1]}).status_code == 204
    r = client.post("/api/traffic/profile", json={"path": "udp.py", "ports": [0]})
    assert r.status_code == 204
    assert (
        client.post("/api/traffic/start", json={"ports": [0], "mult": "10kpps"}).status_code == 204
    )
    ports = {p["port_id"]: p for p in client.get("/api/ports").json()}
    assert ports[0]["state"] == "transmitting"
    stats = client.get("/api/stats").json()
    assert "global" in stats and stats["ports"]["0"]["tx_pps"] == 10_000
    for path in ("pause", "resume", "stop"):
        assert client.post(f"/api/traffic/{path}", json={"ports": [0]}).status_code == 204
    r = client.post("/api/traffic/update", json={"ports": [0], "mult": "2"})
    assert r.status_code == 409 and r.json()["code"] == "invalid_state"  # not active anymore
    assert client.post("/api/stats/clear", json={}).status_code == 204


def test_error_mapping(client):
    connect(client)
    r = client.post("/api/traffic/start", json={"ports": [0]})
    assert r.status_code == 409 and r.json()["code"] == "port_not_acquired"
    client.post("/api/ports/acquire", json={"ports": [0]})
    r = client.post("/api/traffic/profile", json={"path": "evil.exe", "ports": [0]})
    assert r.status_code == 422 and r.json()["code"] == "invalid_profile"
    assert client.post("/api/traffic/start", json={"ports": []}).status_code == 422  # validation


def test_connection_failure_is_502():
    app = create_app(lambda: FakeTrexAdapter(reachable=False))
    with TestClient(app) as c:
        r = c.post("/api/session/connect", json={"host": "10.0.0.1"})
        assert r.status_code == 502 and r.json()["code"] == "connection_failed"


def test_all_adapter_calls_run_on_one_worker_thread(client, fake):
    connect(client)
    client.post("/api/ports/acquire", json={"ports": [0]})
    client.get("/api/ports")
    client.get("/api/stats")
    assert len(fake.threads) == 1
    assert next(iter(fake.threads)).startswith("trex-session")


def test_websocket_pushes_stats_ports_and_events(client):
    connect(client)
    client.post("/api/ports/acquire", json={"ports": [0]})
    with client.websocket_connect("/api/ws") as ws:
        assert ws.receive_json()["type"] == "hello"
        seen = set()
        for _ in range(10):
            seen.add(ws.receive_json()["type"])
            if {"stats", "ports", "events"} <= seen:
                break
        assert {"stats", "ports", "events"} <= seen
    assert client.get("/api/events").json()


def test_token_required_when_configured(fake):
    app = create_app(lambda: fake, BridgeSettings(token="s3cret"))
    with TestClient(app) as c:
        assert c.get("/api/health").status_code == 401
        assert c.get("/api/health", headers={"Authorization": "Bearer nope"}).status_code == 401
        ok = c.get("/api/health", headers={"Authorization": "Bearer s3cret"})
        assert ok.status_code == 200


@pytest.mark.parametrize(
    ("host", "loop"),
    [
        ("127.0.0.1", True),
        ("localhost", True),
        ("::1", True),
        ("0.0.0.0", False),
        ("10.1.2.3", False),
    ],
)
def test_is_loopback(host, loop):
    assert is_loopback(host) is loop


def test_websocket_pushes_pgids(client):
    connect(client)
    client.post("/api/ports/acquire", json={"ports": [0]})
    client.post("/api/traffic/profile", json={"path": "udp_pgid.py", "ports": [0]})
    client.post("/api/traffic/start", json={"ports": [0]})
    assert [f["pg_id"] for f in client.get("/api/stats/pgids").json()["flow"]] == [7, 8]
    with client.websocket_connect("/api/ws") as ws:
        for _ in range(20):
            msg = ws.receive_json()
            if msg["type"] == "pgids":
                assert msg["data"]["latency"][0]["pg_id"] == 8
                break
        else:
            pytest.fail("no pgids message")


def test_api_errors_are_recorded_as_events_with_seq(client):
    connect(client)
    r = client.post("/api/traffic/start", json={"ports": [0]})
    assert r.status_code == 409
    events = client.get("/api/events").json()
    err = [e for e in events if e["source"] == "api"]
    assert err and err[-1]["severity"] == "error"
    assert "traffic/start" in err[-1]["message"] and "port_not_acquired" in err[-1]["message"]
    seqs = [e["seq"] for e in events]
    assert seqs == sorted(seqs) and len(set(seqs)) == len(seqs) and seqs[0] >= 1


def test_events_clear(client):
    connect(client)
    client.post("/api/traffic/start", json={"ports": [0]})
    assert client.get("/api/events").json()
    assert client.post("/api/events/clear").status_code == 204
    assert client.get("/api/events").json() == []


def test_stop_force_over_api(client, fake):
    connect(client)
    fake.simulate_foreign_traffic(1, owner="console")
    r = client.post("/api/traffic/stop", json={"ports": [1]})
    assert r.status_code == 409 and r.json()["code"] == "port_not_acquired"
    assert client.post("/api/traffic/stop", json={"ports": [1], "force": True}).status_code == 204
    ports = {p["port_id"]: p for p in client.get("/api/ports").json()}
    assert ports[1]["state"] == "streams" and ports[1]["owner"] is None
