"""Start/stop TRex through its daemon (#30), with the simulated daemon; option mapping and
input safety of the real one."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from trex_gui.adapter import FakeAstfAdapter, FakeTrexAdapter
from trex_gui.adapter.daemon import DaemonSettings, mode_of, start_options
from trex_gui.adapter.fake import FAKE_TREX, FakeDaemon
from trex_gui.service.api import BridgeSettings, create_app

HOST = "lab1.trex.test"


@pytest.fixture
def client():
    FAKE_TREX.clear()
    FAKE_TREX[HOST] = None  # TRex is stopped
    app = create_app(
        lambda: FakeTrexAdapter(port_count=2),
        BridgeSettings(),
        {"ASTF": lambda: FakeAstfAdapter(port_count=2)},
        FakeDaemon,
    )
    with TestClient(app) as c:
        yield c
    FAKE_TREX.clear()


def add(c: TestClient, host: str = HOST, daemon: dict | None = None) -> str:
    body = {"name": host, "host": host}
    if daemon is not None:
        body["daemon"] = daemon
    r = c.post("/api/servers", json=body)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_options_and_mode():
    s = DaemonSettings(cores=2, software=True, cfg="/etc/trex_cfg_4.yaml")
    assert start_options(s, "STL") == {"software": True, "c": 2, "cfg": "/etc/trex_cfg_4.yaml"}
    assert start_options(DaemonSettings(), "ASTF") == {"astf": True}
    assert mode_of("./_t-rex-64-o --iom 0 --software -c 1 --astf -i --no-key") == "ASTF"
    assert mode_of("./_t-rex-64-o --iom 0 -i --no-key") == "STL"
    assert mode_of(None) is None


@pytest.mark.parametrize(
    "bad",
    [
        {"extra_args": "--foo; rm -rf /"},
        {"extra_args": "$(id)"},
        {"cfg": "/etc/../shadow"},
        {"cfg": "a b`c`"},
        {"mode": "EMU"},
        {"port": 0},
    ],
)
def test_daemon_settings_reject_unsafe_input(bad):
    with pytest.raises(ValidationError):
        DaemonSettings(**bad)


def test_server_can_be_saved_and_seen_while_trex_is_stopped(client):
    sid = add(client, daemon={"mode": "ASTF", "cores": 1, "software": True})
    r = client.get(f"/api/servers/{sid}/daemon")
    assert r.status_code == 200
    st = r.json()
    assert st["reachable"] and not st["running"] and st["state"] == "Idle"
    s = client.get("/api/servers").json()[0]
    assert s["daemon"]["mode"] == "ASTF" and s["daemon_status"]["running"] is False
    # connecting fails cleanly while TRex is down
    r = client.post(f"/api/servers/{sid}/connect")
    assert r.status_code == 502 and r.json()["code"] == "connection_failed"


def test_start_stl_connect_stop_then_astf(client):
    sid = add(client, daemon={})
    r = client.post(f"/api/servers/{sid}/daemon/start", json={"mode": "STL"})
    assert r.status_code == 200, r.text
    s = r.json()
    assert s["connected"] and s["info"]["mode"] == "STL"
    assert s["daemon_status"]["running"] and s["daemon_status"]["mode"] == "STL"
    # starting twice is refused
    r = client.post(f"/api/servers/{sid}/daemon/start", json={"mode": "ASTF"})
    assert r.status_code == 502 and "already running" in r.json()["message"]

    r = client.post(f"/api/servers/{sid}/daemon/stop")
    assert r.status_code == 200
    s = r.json()
    assert not s["connected"] and not s["daemon_status"]["running"]

    r = client.post(f"/api/servers/{sid}/daemon/start", json={"mode": "ASTF"})
    assert r.status_code == 200, r.text
    assert r.json()["info"]["mode"] == "ASTF"  # the bridge picked the ASTF adapter
    events = [e["message"] for e in client.get("/api/events").json()]
    assert "TRex started in STL mode" in events and "TRex stopped" in events
    log = client.get(f"/api/servers/{sid}/daemon/log").json()["log"]
    assert "simulated ASTF" in log


def test_start_without_connect_and_default_mode(client):
    sid = add(client, daemon={"mode": "ASTF"})
    r = client.post(f"/api/servers/{sid}/daemon/start", json={"connect": False})
    assert r.status_code == 200
    s = r.json()
    assert not s["connected"] and s["daemon_status"]["mode"] == "ASTF"  # the entry's default


def test_no_daemon_configured_or_reachable(client):
    plain = add(client, host="plain.trex.test")
    r = client.post(f"/api/servers/{plain}/daemon/start", json={})
    assert r.status_code == 409 and "no TRex daemon configured" in r.json()["message"]
    states = {s["id"]: s for s in client.get("/api/servers").json()}
    assert states[plain]["daemon_status"] is None

    gone = add(client, host="nodaemon.trex.test", daemon={})
    st = client.get(f"/api/servers/{gone}/daemon").json()
    assert st["reachable"] is False and "no TRex daemon" in st["message"]
    r = client.post(f"/api/servers/{gone}/daemon/start", json={})
    assert r.status_code == 502 and r.json()["code"] == "daemon_unreachable"


def test_seed_fills_daemon_into_existing_entry(tmp_path):
    from trex_gui.cli import parse_seed

    f = tmp_path / "servers.json"
    create_app(FakeTrexAdapter, BridgeSettings(servers_file=f, seed_servers=[parse_seed("Demo=h")]))
    seed = parse_seed("Demo=h|daemon=8090,mode=astf,cfg=/etc/trex_cfg_4.yaml,cores=1,software")
    assert seed.daemon == DaemonSettings(
        mode="ASTF", cfg="/etc/trex_cfg_4.yaml", cores=1, software=True
    )
    app = create_app(FakeTrexAdapter, BridgeSettings(servers_file=f, seed_servers=[seed]))
    (e,) = app.state.store.list()
    assert e.daemon is not None and e.daemon.mode == "ASTF"
