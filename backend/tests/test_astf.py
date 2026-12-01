"""ASTF (#8): counter mapping (shapes recorded from TRex v3.08), automatic mode selection on
connect, and the ASTF API on the simulated server."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from trex_gui.adapter import FakeAstfAdapter, FakeTrexAdapter, ServerModeError
from trex_gui.adapter.astf import map_astf_stats
from trex_gui.adapter.stl import _mode_mismatch
from trex_gui.service.api import BridgeSettings, create_app

RAW = {
    "global": {"tx_cps": 5.29, "tx_expected_cps": 5.55, "active_flows": 34.0},
    "traffic": {
        "client": {
            "m_active_flows": 34,
            "m_est_flows": 33,
            "tcps_connects": 33,
            "tcps_closed": 2,
            "tcps_sndbyte": 8466,
            "tcps_rcvbyte": 536672,
            "m_tx_bw_l7_r": 1000.0,
            "err_cwf": 3,
            "err_no_syn": 0,
        },
        "server": {
            "m_active_flows": 33,
            "m_est_flows": 33,
            "tcps_accepts": 33,
            "udps_accepts": 1,
            "tcps_sndbyte": 994914,
            "tcps_rcvbyte": 7719,
        },
    },
    "latency": {
        "0": {
            "hist": {"cnt": 0, "min_usec": 10, "max_usec": 0, "s_avg": 0.0, "histogram": []},
            "stats": {"m_tx_pkt_ok": 453, "m_pkt_ok": 0, "m_jitter": 0},
        },
        "1": {
            "hist": {
                "cnt": 72,
                "min_usec": 10,
                "max_usec": 33011,
                "s_avg": 12938.0,
                "histogram": [{"key": 3000, "val": 1}, {"key": 10000, "val": 29}],
            },
            "stats": {"m_tx_pkt_ok": 171, "m_pkt_ok": 81, "m_jitter": 7727, "m_seq_error": 122},
        },
    },
}


def test_map_astf_stats():
    s = map_astf_stats(RAW, "STATE_TX")
    assert s.profile_state == "transmitting" and s.cps == pytest.approx(5.29)
    assert (s.client.connects, s.client.closed, s.client.active_flows) == (33, 2, 34)
    assert (s.client.tx_bytes, s.client.rx_bytes) == (8466, 536672)
    assert s.client.errors == {"err_cwf": 3}  # zeros dropped
    assert s.server.connects == 34  # tcp + udp accepts
    lat0, lat1 = s.latency
    assert lat0.min_usec == 0  # no samples yet: no fake minimum
    assert (lat1.port, lat1.rx_pkts, lat1.avg_usec, lat1.max_usec) == (1, 81, 12938.0, 33011)
    assert lat1.jitter_usec == 7727 and lat1.seq_errors == 122
    assert lat1.histogram == {3000: 1, 10000: 29}
    assert map_astf_stats({}, "STATE_ASTF_PARSE").profile_state == "busy"


def test_mode_mismatch_message():
    msg = (
        "RPC configuration mismatch - server RPC configuration: 'ASTF', "
        "client RPC configuration: 'STL'"
    )
    assert _mode_mismatch(Exception(msg)) == "ASTF"
    assert _mode_mismatch(Exception("something else")) is None


def test_fake_stl_adapter_reports_astf_server():
    from trex_gui.adapter import ConnectionConfig

    with pytest.raises(ServerModeError) as e:
        FakeTrexAdapter().connect(ConnectionConfig(host="lab-astf.example"))
    assert e.value.server_mode == "ASTF"


@pytest.fixture
def client(tmp_path):
    app = create_app(
        lambda: FakeTrexAdapter(port_count=2),
        BridgeSettings(),
        {"ASTF": lambda: FakeAstfAdapter(port_count=2)},
    )
    with TestClient(app) as c:
        yield c


def _connect(c: TestClient, host: str) -> tuple[str, dict]:
    sid = c.post("/api/servers", json={"name": host, "host": host}).json()["id"]
    r = c.post(f"/api/servers/{sid}/connect")
    assert r.status_code == 200, r.text
    return sid, r.json()


def test_connect_picks_the_astf_adapter_and_runs_traffic(client, tmp_path):
    sid, info = _connect(client, "trex-astf.lab")
    assert info["mode"] == "ASTF"
    assert client.get("/api/servers").json()[0]["info"]["mode"] == "ASTF"
    # ASTF takes the whole server: acquiring "port 0" acquires all
    assert client.post(f"/api/servers/{sid}/ports/acquire", json={"ports": [0]}).status_code == 204
    assert all(p["acquired"] for p in client.get(f"/api/servers/{sid}/ports").json())

    prof = tmp_path / "http_simple.py"
    prof.write_text("def register():\n    pass\n", encoding="utf-8")
    r = client.post(
        f"/api/servers/{sid}/traffic/profile", json={"path": str(prof), "ports": [0, 1]}
    )
    assert r.status_code == 204, r.text
    assert client.get(f"/api/servers/{sid}/astf/stats").json()["profile_state"] == "loaded"

    r = client.post(f"/api/servers/{sid}/astf/start", json={"mult": 2, "latency_pps": 100})
    assert r.status_code == 204, r.text
    ports = client.get(f"/api/servers/{sid}/ports").json()
    assert {p["state"] for p in ports} == {"transmitting"}
    s = client.get(f"/api/servers/{sid}/astf/stats").json()
    assert s["profile_state"] == "transmitting" and s["cps"] == 200
    assert s["latency"] and s["client"]["active_flows"] > 0

    # no pause in ASTF; the rate changes with update
    r = client.post(f"/api/servers/{sid}/traffic/pause", json={"ports": [0, 1]})
    assert r.status_code == 409 and "paused" in r.json()["message"]
    r = client.post(f"/api/servers/{sid}/traffic/update", json={"ports": [0, 1], "mult": "5"})
    assert r.status_code == 204
    assert client.get(f"/api/servers/{sid}/astf/stats").json()["cps"] == 500
    r = client.post(f"/api/servers/{sid}/traffic/update", json={"ports": [0, 1], "mult": "50%"})
    assert r.status_code == 409  # ASTF multipliers are plain numbers

    assert (
        client.post(f"/api/servers/{sid}/traffic/stop", json={"ports": [0, 1]}).status_code == 204
    )
    s = client.get(f"/api/servers/{sid}/astf/stats").json()
    assert s["profile_state"] == "loaded" and s["client"]["connects"] > 0
    r = client.post(f"/api/servers/{sid}/traffic/remove-streams", json={"ports": [0, 1]})
    assert r.status_code == 204
    assert client.get(f"/api/servers/{sid}/astf/stats").json()["profile_state"] == "idle"


def test_astf_calls_on_an_stl_server_are_rejected(client):
    sid, info = _connect(client, "trex-stl.lab")
    assert info["mode"] == "STL"
    r = client.post(f"/api/servers/{sid}/astf/start", json={"mult": 1})
    assert r.status_code == 409 and "Stateless" in r.json()["message"]
    assert client.get(f"/api/servers/{sid}/astf/stats").status_code == 409


def test_astf_start_validation(client):
    sid, _ = _connect(client, "trex-astf.lab")
    for bad in ({"mult": 0}, {"mult": 1, "latency_pps": -1}):
        assert client.post(f"/api/servers/{sid}/astf/start", json=bad).status_code == 422


def test_seed_servers_added_when_missing(tmp_path):
    """A new demo server (e.g. the ASTF one) appears even when the database already exists."""
    from trex_gui.servers import ServerEntryIn

    f = tmp_path / "servers.json"
    create_app(
        FakeTrexAdapter,
        BridgeSettings(servers_file=f, seed_servers=[ServerEntryIn(name="Demo STL", host="a")]),
    )
    app = create_app(
        FakeTrexAdapter,
        BridgeSettings(
            servers_file=f,
            seed_servers=[
                ServerEntryIn(name="Demo STL", host="a"),
                ServerEntryIn(name="Demo ASTF", host="b"),
            ],
        ),
    )
    names = sorted(e.name for e in app.state.store.list())
    assert names == ["Demo ASTF", "Demo STL"]
