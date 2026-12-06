"""Server list import/export as YAML or JSON (#35)."""

from __future__ import annotations

import json

import pytest
import yaml
from fastapi.testclient import TestClient

from trex_gui.adapter import FakeTrexAdapter
from trex_gui.service.api import BridgeSettings, create_app


@pytest.fixture
def client():
    app = create_app(lambda: FakeTrexAdapter(port_count=4), BridgeSettings(stats_interval=3600))
    with TestClient(app) as c:
        yield c


def add(c: TestClient, name: str, host: str, **kw) -> str:
    r = c.post("/api/servers", json={"name": name, "host": host, **kw})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def setup_lab(c: TestClient) -> str:
    sid = add(c, "Lab A", "10.0.0.1", daemon={"mode": "STL", "cores": 2, "software": True})
    add(c, "Lab B", "10.0.0.2", sync_port=14501)
    assert c.post(f"/api/servers/{sid}/connect").status_code == 200
    r = c.put(
        f"/api/servers/{sid}/port-groups",
        json={"groups": [{"name": "Uplinks", "src": [0, 2], "dst": [1, 3], "bidirectional": True}]},
    )
    assert r.status_code == 200, r.text
    r = c.put(f"/api/servers/{sid}/ports/1/settings", json={"name": "to DUT", "discovery": True})
    assert r.status_code == 200, r.text
    return sid


@pytest.mark.parametrize("fmt", ["yaml", "json"])
def test_export_has_everything_needed_and_no_local_ids(client, fmt):
    setup_lab(client)
    r = client.get(f"/api/servers/export?format={fmt}")
    assert r.status_code == 200
    assert f'filename="trex-gui-servers.{fmt}"' in r.headers["content-disposition"]
    doc = yaml.safe_load(r.text) if fmt == "yaml" else json.loads(r.text)
    assert doc["format"] == "trex-gui-servers" and doc["version"] == 1
    a, b = doc["servers"]
    assert (a["name"], a["host"], b["name"], b["sync_port"]) == (
        "Lab A",
        "10.0.0.1",
        "Lab B",
        14501,
    )
    assert a["daemon"]["mode"] == "STL" and a["daemon"]["cores"] == 2
    assert a["port_groups"][0]["src"] == [0, 2]
    assert a["port_settings"]["1"] == {"name": "to DUT", "discovery": True}
    for key in ("id", "created_at", "last_connected_at"):
        assert key not in a


@pytest.mark.parametrize("fmt", ["yaml", "json"])
def test_round_trip_into_another_gui(client, fmt):
    setup_lab(client)
    text = client.get(f"/api/servers/export?format={fmt}").text
    app = create_app(lambda: FakeTrexAdapter(port_count=4), BridgeSettings(stats_interval=3600))
    with TestClient(app) as other:
        r = other.post("/api/servers/import", content=text)
        assert r.status_code == 200, r.text
        assert r.json() == {"added": ["Lab A", "Lab B"], "updated": []}
        servers = {s["name"]: s for s in other.get("/api/servers").json()}
        a = servers["Lab A"]
        assert a["daemon"]["software"] is True
        assert a["port_groups"][0]["name"] == "Uplinks"
        assert a["port_settings"]["1"]["name"] == "to DUT"


def test_import_merges_by_name_and_never_deletes(client):
    sid = setup_lab(client)
    add(client, "Keep me", "10.0.0.9")
    doc = """
servers:
  - name: lab a          # same server, other case: updated in place
    host: 10.9.9.9
  - name: Lab C
    host: lab-c.example
    daemon: {mode: ASTF}
"""
    r = client.post(
        "/api/servers/import", content=doc, headers={"content-type": "application/yaml"}
    )
    assert r.status_code == 200, r.text
    assert r.json() == {"added": ["Lab C"], "updated": ["lab a"]}
    servers = {s["name"]: s for s in client.get("/api/servers").json()}
    assert set(servers) == {"lab a", "Lab B", "Lab C", "Keep me"}
    a = servers["lab a"]
    assert a["id"] == sid and a["host"] == "10.9.9.9"
    # groups and port settings stay when the file leaves them out
    assert a["port_groups"][0]["name"] == "Uplinks"
    assert a["port_settings"]["1"]["name"] == "to DUT"
    assert servers["Lab C"]["daemon"]["mode"] == "ASTF"


def test_a_bare_json_list_is_accepted(client):
    r = client.post("/api/servers/import", json=[{"name": "X", "host": "10.1.1.1"}])
    assert r.status_code == 200 and r.json()["added"] == ["X"]


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ("servers: [", "not valid YAML or JSON"),
        ("format: something-else\nservers: []", "not a TRex GUI server list"),
        ("version: 99\nservers: []", "newer than this GUI"),
        ("hello", "expected a list of servers"),
        ("- name: A\n  host: h\n- name: a\n  host: h2", "appears twice"),
        ("- name: A\n  host: h\n  sync_port: 99999", "entry 1 ('A'): sync_port"),
        (
            "- name: A\n  host: h\n  daemon: {extra_args: '; rm -rf /'}",
            "entry 1 ('A'): daemon.extra_args",
        ),
        (
            "- name: A\n  host: h\n  port_groups: [{name: G, src: [0], dst: [0]}]",
            "entry 1 ('A')",
        ),
    ],
)
def test_invalid_files_change_nothing(client, body, message):
    add(client, "Existing", "10.0.0.1")
    before = client.get("/api/servers").json()
    r = client.post("/api/servers/import", content=body)
    assert r.status_code == 422, r.text
    assert r.json()["code"] == "invalid_import"
    assert message in r.json()["message"]
    assert client.get("/api/servers").json() == before


def test_import_is_announced_as_an_event(client):
    client.post("/api/servers/import", json=[{"name": "X", "host": "10.1.1.1"}])
    events = client.get("/api/events").json()
    assert any("Imported server list: 1 added, 0 updated" in e["message"] for e in events)
