"""Bridge API tests using the fake adapter (no TRex server needed). Refs #4, #16, #18."""

from __future__ import annotations

import json
import threading

import pytest
from fastapi.testclient import TestClient

from trex_gui.adapter import FakeTrexAdapter
from trex_gui.servers import ServerEntryIn
from trex_gui.service.api import BridgeSettings, create_app, is_loopback


class RecordingFake(FakeTrexAdapter):
    """Records which thread executes each adapter call."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.threads: set[str] = set()

    def __getattribute__(self, name):
        attr = super().__getattribute__(name)
        # is_connected() is a flag read the session manager may do from the event loop
        if callable(attr) and not name.startswith("_") and name not in ("threads", "is_connected"):

            def wrapped(*a, **k):
                object.__getattribute__(self, "threads").add(threading.current_thread().name)
                return attr(*a, **k)

            return wrapped
        return attr


@pytest.fixture
def made() -> list[RecordingFake]:
    """Every adapter the bridge created (one per connected server)."""
    return []


@pytest.fixture
def client(made):
    def factory():
        made.append(RecordingFake(port_count=2))
        return made[-1]

    app = create_app(factory, BridgeSettings(stats_interval=0.05))
    with TestClient(app) as c:
        yield c


def add_server(c: TestClient, name: str = "Lab A", host: str = "10.0.0.1", **kw) -> str:
    r = c.post("/api/servers", json={"name": name, "host": host, **kw})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def connect(c: TestClient, name: str = "Lab A") -> str:
    sid = add_server(c, name)
    r = c.post(f"/api/servers/{sid}/connect")
    assert r.status_code == 200, r.text
    return sid


def test_openapi_schema_served(client):
    paths = client.get("/api/openapi.json").json()["paths"]
    assert {
        "/api/servers",
        "/api/servers/{sid}/connect",
        "/api/servers/{sid}/traffic/start",
    } <= set(paths)


# --- server database (#18) ---------------------------------------------------------------
def test_server_crud_and_unique_names(client):
    sid = add_server(client, "Lab A", "10.0.0.1", sync_port=4511)
    (s,) = client.get("/api/servers").json()
    assert (s["name"], s["host"], s["sync_port"], s["connected"]) == (
        "Lab A",
        "10.0.0.1",
        4511,
        False,
    )
    assert s["last_connected_at"] is None and s["created_at"] > 0
    r = client.post("/api/servers", json={"name": " lab a ", "host": "x"})
    assert r.status_code == 409 and r.json()["code"] == "name_conflict"
    r = client.put(f"/api/servers/{sid}", json={"name": "Lab A (rack 3)", "host": "10.0.0.9"})
    assert r.status_code == 200 and r.json()["host"] == "10.0.0.9"
    assert client.delete(f"/api/servers/{sid}").status_code == 204
    assert client.get("/api/servers").json() == []
    r = client.delete(f"/api/servers/{sid}")
    assert r.status_code == 404 and r.json()["code"] == "server_not_found"


@pytest.mark.parametrize(
    "bad", [{"name": "", "host": "h"}, {"name": "x", "host": "  "}, {"name": "x" * 65, "host": "h"}]
)
def test_server_validation(client, bad):
    assert client.post("/api/servers", json=bad).status_code == 422


def test_connect_sets_last_connected_and_disconnect(client):
    sid = connect(client)
    (s,) = client.get("/api/servers").json()
    assert s["connected"] and s["info"]["port_count"] == 2 and s["last_connected_at"] > 0
    assert client.post(f"/api/servers/{sid}/disconnect").status_code == 204
    (s,) = client.get("/api/servers").json()
    assert not s["connected"] and s["info"] is None and s["last_connected_at"] > 0


def test_store_persists_across_restarts(tmp_path):
    path = tmp_path / "servers.json"
    with TestClient(create_app(FakeTrexAdapter, BridgeSettings(servers_file=path))) as c:
        sid = add_server(c, "Persistent", "10.9.9.9")
        c.post(f"/api/servers/{sid}/connect")
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["version"] == 1 and saved["servers"][0]["name"] == "Persistent"
    with TestClient(create_app(FakeTrexAdapter, BridgeSettings(servers_file=path))) as c:
        (s,) = c.get("/api/servers").json()
        assert s["id"] == sid and s["last_connected_at"] and not s["connected"]


def test_corrupt_store_is_moved_aside(tmp_path):
    path = tmp_path / "servers.json"
    path.write_text("{not json", encoding="utf-8")
    with TestClient(create_app(FakeTrexAdapter, BridgeSettings(servers_file=path))) as c:
        assert c.get("/api/servers").json() == []
    assert list(tmp_path.glob("servers.broken-*.json"))


def test_seed_only_into_empty_store(tmp_path):
    seed = [ServerEntryIn(name="Demo", host="demo")]
    path = tmp_path / "s.json"
    for _ in range(2):
        with TestClient(
            create_app(FakeTrexAdapter, BridgeSettings(servers_file=path, seed_servers=seed))
        ) as c:
            assert [s["name"] for s in c.get("/api/servers").json()] == ["Demo"]


def test_delete_disconnects(client, made):
    sid = connect(client)
    assert client.delete(f"/api/servers/{sid}").status_code == 204
    assert not made[-1].is_connected()


# --- several servers at once (central dashboard, #18) --------------------------------------
def test_multiple_servers_are_independent(client, made):
    a, b = connect(client, "Lab A"), connect(client, "Lab B")
    assert len(made) == 2 and made[0] is not made[1]
    client.post(f"/api/servers/{a}/ports/acquire", json={"ports": [0]})
    client.post(f"/api/servers/{a}/traffic/profile", json={"path": "udp.py", "ports": [0]})
    client.post(f"/api/servers/{a}/traffic/start", json={"ports": [0], "mult": "10kpps"})
    pa = {p["port_id"]: p for p in client.get(f"/api/servers/{a}/ports").json()}
    pb = {p["port_id"]: p for p in client.get(f"/api/servers/{b}/ports").json()}
    assert pa[0]["state"] == "transmitting" and pb[0]["state"] == "idle"
    assert client.get(f"/api/servers/{b}/stats").json()["total"]["tx_pps"] == 0
    # each server has its own worker thread
    assert made[0].threads.isdisjoint(made[1].threads)
    assert all(
        t.startswith(f"trex-{sid}") for sid, f in ((a, made[0]), (b, made[1])) for t in f.threads
    )
    client.post(f"/api/servers/{a}/disconnect")
    assert client.get(f"/api/servers/{b}/ports").status_code == 200


def test_not_connected_and_unknown_server(client):
    sid = add_server(client)
    r = client.get(f"/api/servers/{sid}/ports")
    assert r.status_code == 409 and r.json()["code"] == "not_connected"
    assert client.get("/api/servers/0000deadbeef/ports").status_code == 404


def test_traffic_flow_over_rest(client):
    sid = connect(client)
    base = f"/api/servers/{sid}"
    assert client.post(f"{base}/ports/acquire", json={"ports": [0, 1]}).status_code == 204
    assert (
        client.post(f"{base}/traffic/profile", json={"path": "udp.py", "ports": [0]}).status_code
        == 204
    )
    r = client.post(f"{base}/traffic/start", json={"ports": [0], "mult": "10kpps"})
    assert r.status_code == 204
    stats = client.get(f"{base}/stats").json()
    assert "global" in stats and stats["ports"]["0"]["tx_pps"] == 10_000
    for path in ("pause", "resume", "stop"):
        assert client.post(f"{base}/traffic/{path}", json={"ports": [0]}).status_code == 204
    r = client.post(f"{base}/traffic/update", json={"ports": [0], "mult": "2"})
    assert r.status_code == 409 and r.json()["code"] == "invalid_state"
    assert client.post(f"{base}/stats/clear", json={}).status_code == 204


def test_error_mapping(client):
    sid = connect(client)
    base = f"/api/servers/{sid}"
    r = client.post(f"{base}/traffic/start", json={"ports": [0]})
    assert r.status_code == 409 and r.json()["code"] == "port_not_acquired"
    client.post(f"{base}/ports/acquire", json={"ports": [0]})
    r = client.post(f"{base}/traffic/profile", json={"path": "evil.exe", "ports": [0]})
    assert r.status_code == 422 and r.json()["code"] == "invalid_profile"
    assert client.post(f"{base}/traffic/start", json={"ports": []}).status_code == 422


def test_connection_failure_is_502_and_not_marked_connected():
    with TestClient(create_app(lambda: FakeTrexAdapter(reachable=False))) as c:
        sid = add_server(c)
        r = c.post(f"/api/servers/{sid}/connect")
        assert r.status_code == 502 and r.json()["code"] == "connection_failed"
        (s,) = c.get("/api/servers").json()
        assert not s["connected"] and s["last_connected_at"] is None


def test_websocket_pushes_tagged_with_server(client):
    sid = connect(client)
    client.post(f"/api/servers/{sid}/ports/acquire", json={"ports": [0]})
    with client.websocket_connect("/api/ws") as ws:
        assert ws.receive_json()["type"] == "hello"
        servers = ws.receive_json()
        assert servers["type"] == "servers" and servers["data"][0]["connected"]
        seen = {}
        for _ in range(20):
            msg = ws.receive_json()
            seen[msg["type"]] = msg
            if {"stats", "ports", "pgids", "events"} <= set(seen):
                break
        assert {"stats", "ports", "pgids", "events"} <= set(seen)
        assert seen["stats"]["server"] == sid and seen["ports"]["server"] == sid
        assert all(e["server"] == sid for e in seen["events"]["data"])


def test_websocket_announces_server_list_changes(client):
    with client.websocket_connect("/api/ws") as ws:
        ws.receive_json()  # hello
        assert ws.receive_json() == {"type": "servers", "data": []}
        add_server(client, "New")
        msg = ws.receive_json()
        assert msg["type"] == "servers" and msg["data"][0]["name"] == "New"


def test_token_required_when_configured():
    app = create_app(FakeTrexAdapter, BridgeSettings(token="s3cret"))
    with TestClient(app) as c:
        assert c.get("/api/health").status_code == 401
        assert c.get("/api/health", headers={"Authorization": "Bearer nope"}).status_code == 401
        assert c.get("/api/health", headers={"Authorization": "Bearer s3cret"}).status_code == 200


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


def test_api_errors_are_recorded_as_events_with_server(client):
    sid = connect(client)
    assert client.post(f"/api/servers/{sid}/traffic/start", json={"ports": [0]}).status_code == 409
    events = client.get("/api/events").json()
    err = [e for e in events if e["source"] == "api"][-1]
    assert err["severity"] == "error" and err["server"] == sid
    assert err["message"].startswith("[port_not_acquired] traffic/start:")
    seqs = [e["seq"] for e in events]
    assert seqs == sorted(seqs) and len(set(seqs)) == len(seqs) and seqs[0] >= 1


def test_events_clear(client):
    sid = connect(client)
    client.post(f"/api/servers/{sid}/traffic/start", json={"ports": [0]})
    assert client.get("/api/events").json()
    assert client.post("/api/events/clear").status_code == 204
    assert client.get("/api/events").json() == []


def test_stop_force_over_api(client, made):
    sid = connect(client)
    made[-1].simulate_foreign_traffic(1, owner="console")
    r = client.post(f"/api/servers/{sid}/traffic/stop", json={"ports": [1]})
    assert r.status_code == 409 and r.json()["code"] == "port_not_acquired"
    r = client.post(f"/api/servers/{sid}/traffic/stop", json={"ports": [1], "force": True})
    assert r.status_code == 204
    ports = {p["port_id"]: p for p in client.get(f"/api/servers/{sid}/ports").json()}
    assert ports[1]["state"] == "streams" and ports[1]["owner"] is None


def test_pgids_over_rest(client):
    sid = connect(client)
    base = f"/api/servers/{sid}"
    client.post(f"{base}/ports/acquire", json={"ports": [0]})
    client.post(f"{base}/traffic/profile", json={"path": "udp_pgid.py", "ports": [0]})
    client.post(f"{base}/traffic/start", json={"ports": [0]})
    assert [f["pg_id"] for f in client.get(f"{base}/stats/pgids").json()["flow"]] == [7, 8]


# --- port groups (#21) ----------------------------------------------------------------------
def test_default_port_groups_are_trex_pairs(client):
    sid = add_server(client)
    (s,) = client.get("/api/servers").json()
    assert s["port_groups"] is None and s["effective_port_groups"] == []  # port count unknown
    client.post(f"/api/servers/{sid}/connect")
    (s,) = client.get("/api/servers").json()
    assert s["effective_port_groups"] == [
        {"name": "Ports 0↔1", "src": [0], "dst": [1], "bidirectional": True}
    ]


def test_define_validate_and_reset_port_groups(made):
    def factory():
        made.append(RecordingFake(port_count=4))
        return made[-1]

    with TestClient(create_app(factory, BridgeSettings())) as c:
        sid = add_server(c)
        c.post(f"/api/servers/{sid}/connect")
        groups = [
            {"name": "Uplink", "src": [0], "dst": [3], "bidirectional": False},
            {"name": "Core", "src": [2], "dst": [1]},
        ]
        r = c.put(f"/api/servers/{sid}/port-groups", json={"groups": groups})
        assert r.status_code == 200, r.text
        assert [g["name"] for g in r.json()["effective_port_groups"]] == ["Uplink", "Core"]
        assert r.json()["port_groups"][1]["bidirectional"] is True  # default both directions

        bad = {
            "same port": [{"name": "x", "src": [1], "dst": [1]}],
            "no source": [{"name": "x", "src": [], "dst": [1]}],
            "no destination": [{"name": "x", "src": [0]}],
            "uneven counts": [{"name": "x", "src": [0, 2], "dst": [1]}],
            "port twice": [{"name": "x", "src": [0, 2], "dst": [1, 2]}],
            "port reused": [{"name": "a", "src": 0, "dst": 1}, {"name": "b", "src": 1, "dst": 2}],
            "dup name": [{"name": "a", "src": 0, "dst": 1}, {"name": "A ", "src": 2, "dst": 3}],
            "no such port": [{"name": "a", "src": 0, "dst": 7}],
        }
        for case, g in bad.items():
            r = c.put(f"/api/servers/{sid}/port-groups", json={"groups": g})
            assert r.status_code == 422, (case, r.text)
        assert c.get("/api/servers").json()[0]["port_groups"][0]["name"] == "Uplink"  # unchanged

        r = c.put(f"/api/servers/{sid}/port-groups", json={"groups": None})
        assert r.json()["port_groups"] is None
        assert [(g["src"], g["dst"]) for g in r.json()["effective_port_groups"]] == [
            ([0], [1]),
            ([2], [3]),
        ]


def test_multi_port_group_pairs_by_order(made):
    """#23: one group with several source and destination ports; src[i] pairs with dst[i]."""

    def factory():
        made.append(RecordingFake(port_count=4))
        return made[-1]

    with TestClient(create_app(factory, BridgeSettings())) as c:
        sid = add_server(c)
        c.post(f"/api/servers/{sid}/connect")
        g = {"name": "All", "src": [0, 3], "dst": [1, 2]}
        r = c.put(f"/api/servers/{sid}/port-groups", json={"groups": [g]})
        assert r.status_code == 200, r.text
        assert r.json()["effective_port_groups"] == [{**g, "bidirectional": True}]


def test_single_port_groups_from_21_still_load(tmp_path):
    """servers.json written by #21 stored src/dst as single ports."""
    from trex_gui.servers import ServerStore

    f = tmp_path / "servers.json"
    f.write_text(
        '{"version": 1, "servers": [{"id": "a", "name": "A", "host": "h", "created_at": 1,'
        ' "port_groups": [{"name": "G", "src": 2, "dst": 3, "bidirectional": false}]}]}',
        encoding="utf-8",
    )
    (e,) = ServerStore(f).list()
    assert e.port_groups[0].src == [2] and e.port_groups[0].dst == [3]
    assert e.port_groups[0].pairs == [(2, 3)]


def test_port_groups_survive_server_edit(client):
    sid = add_server(client)
    client.put(
        f"/api/servers/{sid}/port-groups", json={"groups": [{"name": "G", "src": [0], "dst": [1]}]}
    )
    client.put(f"/api/servers/{sid}", json={"name": "Renamed", "host": "10.0.0.2"})
    assert client.get("/api/servers").json()[0]["port_groups"][0]["name"] == "G"


def test_profile_directions_over_api(client, made):
    sid = connect(client)
    client.post(f"/api/servers/{sid}/ports/acquire", json={"ports": [0, 1]})
    r = client.post(
        f"/api/servers/{sid}/traffic/profile",
        json={"path": "imix.py", "ports": [1, 0], "directions": {"1": 0, "0": 1}},
    )
    assert r.status_code == 204, r.text
    assert (made[-1]._ports[1].direction, made[-1]._ports[0].direction) == (0, 1)


# --- port names and LLDP/CDP discovery (#25, #26) -----------------------------------------
def test_port_names_set_clear_and_validate(client):
    sid = connect(client)
    r = client.put(f"/api/servers/{sid}/ports/1/settings", json={"name": " to DUT eth1 "})
    assert r.status_code == 200, r.text
    assert r.json()["port_settings"] == {"1": {"name": "to DUT eth1", "discovery": False}}
    # only the given fields change
    client.put(f"/api/servers/{sid}/ports/1/settings", json={"discovery": True})
    s = client.get("/api/servers").json()[0]
    assert s["port_settings"]["1"] == {"name": "to DUT eth1", "discovery": True}
    # names survive an edit of the server entry
    client.put(f"/api/servers/{sid}", json={"name": "Renamed", "host": "10.0.0.1"})
    assert client.get("/api/servers").json()[0]["port_settings"]["1"]["name"] == "to DUT eth1"
    # clearing both drops the entry
    client.put(f"/api/servers/{sid}/ports/1/settings", json={"name": "", "discovery": False})
    assert client.get("/api/servers").json()[0]["port_settings"] == {}
    # validation
    assert client.put(f"/api/servers/{sid}/ports/7/settings", json={"name": "x"}).status_code == 422
    r = client.put(f"/api/servers/{sid}/ports/0/settings", json={"name": "x" * 65})
    assert r.status_code == 422


def test_discovery_finds_the_looped_peer_with_its_name(client):
    sid = connect(client)
    for p, name in ((0, "west"), (1, "east")):
        client.put(f"/api/servers/{sid}/ports/{p}/settings", json={"name": name, "discovery": True})
    ports = client.get(f"/api/servers/{sid}/ports").json()
    assert ports[0]["discovery"] and not ports[0]["discovery_active"]
    assert ports[0]["discovery_note"] == "acquire the port to run discovery"
    client.post(f"/api/servers/{sid}/ports/acquire", json={"ports": [0, 1]})  # runs a sync
    ports = client.get(f"/api/servers/{sid}/ports").json()
    assert all(p["discovery_active"] for p in ports)
    lldp, cdp = ports[0]["neighbors"]
    assert (lldp["protocol"], lldp["system_name"], lldp["port_id"]) == ("LLDP", "Lab A", "Port 1")
    assert lldp["port_description"] == "Port 1 (east)"
    assert cdp["protocol"] == "CDP" and cdp["platform"] == "TRex"
    # switching off stops it and forgets the neighbors
    client.put(f"/api/servers/{sid}/ports/1/settings", json={"discovery": False})
    ports = client.get(f"/api/servers/{sid}/ports").json()
    assert ports[0]["neighbors"] == [] and not ports[1]["discovery"]


# --- #43: every start begins with counters at zero ------------------------------------------
def test_start_clears_the_counters_of_its_ports_first(made):
    def factory():
        made.append(RecordingFake(port_count=4))
        return made[-1]

    app = create_app(factory, BridgeSettings(stats_interval=3600))
    with TestClient(app) as c:
        sid = connect(c)
        base = f"/api/servers/{sid}"
        c.post(f"{base}/ports/acquire", json={"ports": [0, 1, 2, 3]})
        for ports in ([0, 1], [2, 3]):
            c.post(f"{base}/traffic/profile", json={"path": "udp_pgid.py", "ports": ports})
        trex = made[-1]
        assert c.post(f"{base}/traffic/start", json={"ports": [0, 1]}).status_code == 204
        # nothing else sends: the server-wide pg_id statistics are cleared too
        assert trex.cleared == [([0, 1], True)]
        # group 2+3 starts while 0+1 send: only its own ports, pg_id statistics stay
        assert c.post(f"{base}/traffic/start", json={"ports": [2, 3]}).status_code == 204
        assert trex.cleared[-1] == ([2, 3], False)
        assert c.get(f"{base}/stats").json()["ports"]["2"]["opackets"] < 1000
        msgs = [e["message"] for e in c.get("/api/events").json() if e["source"] == "bridge"]
        assert "Counters cleared before the start (ports [0, 1])" in msgs
        assert any(
            m.startswith("Counters cleared before the start (ports [2, 3]; pg_id") for m in msgs
        )
