"""#51: a config saved while TRex runs is not used until TRex starts again. The GUI tells
it (config_pending) and restarts TRex on request (daemon/restart)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from test_trex_config import LOOPBACK  # same folder (pytest puts it on sys.path)

from trex_gui.adapter import FakeAstfAdapter, FakeTrexAdapter
from trex_gui.adapter.daemon import (
    PUSHED_CFG,
    DaemonError,
    DaemonSettings,
    DaemonStatus,
    OfficialDaemon,
    cfg_of,
    config_pending,
)
from trex_gui.adapter.fake import FAKE_STARTED_CFG, FAKE_STARTED_SOURCE, FAKE_TREX, FakeDaemon
from trex_gui.adapter.trex_config import parse_config, render_yaml
from trex_gui.service.api import BridgeSettings, create_app

CFG = parse_config(LOOPBACK)
OTHER = parse_config({**LOOPBACK, "c": 2})
PUSHED = f"/tmp/trex_files/{PUSHED_CFG}"


def test_cfg_of_reads_the_command_line():
    assert cfg_of(f"./_t-rex-64 --iom 0 --cfg {PUSHED} -i --astf") == PUSHED
    assert cfg_of("./_t-rex-64 --cfg=/etc/trex_cfg_4.yaml -i") == "/etc/trex_cfg_4.yaml"
    assert cfg_of("./_t-rex-64 --iom 0 -i") is None
    assert cfg_of(None) is None


def running(source, used=None):
    return DaemonStatus(
        reachable=True, running=True, running_config=source, running_trex_config=used
    )


@pytest.mark.parametrize(
    ("saved", "st", "pending"),
    [
        (CFG, running("gui", CFG), False),
        (OTHER, running("gui", CFG), True),  # changed after the start
        (None, running("gui", CFG), True),  # removed: the next start uses the host file
        (CFG, running("gui", None), False),  # not read back: not known, do not ask
        (CFG, running("host"), True),  # TRex runs with the host file, the GUI has a config
        (None, running("host"), False),
        (OTHER, DaemonStatus(reachable=True, running=False), False),  # stopped
        (OTHER, None, False),
    ],
)
def test_config_pending(saved, st, pending):
    assert config_pending(saved, st) is pending


class _Stub(OfficialDaemon):
    """OfficialDaemon with the daemon's answers given by the test."""

    def __init__(self, files):
        super().__init__("h", DaemonSettings(), "me")
        self.files = files

    def _call(self, fn_name, *args, **kwargs):
        assert fn_name == "get_file"
        v = self.files.get(args[0])
        if isinstance(v, Exception):
            raise v
        return v


def test_official_daemon_reads_back_the_pushed_config():
    yaml_text = render_yaml(CFG).encode()
    d = _Stub({PUSHED: yaml_text})
    assert d._running_config(f"./_t-rex-64 --cfg {PUSHED} -i") == ("gui", CFG)
    assert d._running_config("./_t-rex-64 -i") == ("host", None)
    assert d._running_config("./_t-rex-64 --cfg /etc/trex_cfg_4.yaml -i") == ("host", None)
    assert d._running_config(None) == (None, None)
    gone = _Stub({PUSHED: DaemonError("Can't get requested file")})
    assert gone._running_config(f"./_t-rex-64 --cfg {PUSHED}") == ("gui", None)
    broken = _Stub({PUSHED: b"interfaces: [}"})
    assert broken._running_config(f"./_t-rex-64 --cfg {PUSHED}") == ("gui", None)


# --- API ------------------------------------------------------------------------------------
HOST = "lab.trex.test"


@pytest.fixture
def client():
    for d in (FAKE_TREX, FAKE_STARTED_CFG, FAKE_STARTED_SOURCE):
        d.clear()
    FAKE_TREX[HOST] = None
    app = create_app(
        lambda: FakeTrexAdapter(port_count=2),
        BridgeSettings(),
        {"ASTF": lambda: FakeAstfAdapter(port_count=2)},
        FakeDaemon,
    )
    with TestClient(app) as c:
        yield c
    for d in (FAKE_TREX, FAKE_STARTED_CFG, FAKE_STARTED_SOURCE):
        d.clear()


def state(c, sid):
    return next(s for s in c.get("/api/servers").json() if s["id"] == sid)


def test_save_while_running_is_pending_until_restart(client):
    r = client.post(
        "/api/servers", json={"name": "lab", "host": HOST, "daemon": {"trex_config": LOOPBACK}}
    )
    sid = r.json()["id"]
    assert client.post(f"/api/servers/{sid}/daemon/start", json={"mode": "ASTF"}).status_code == 200
    client.get(f"/api/servers/{sid}/daemon")
    s = state(client, sid)
    assert s["connected"] and s["daemon_status"]["running_config"] == "gui"
    assert s["config_pending"] is False

    r = client.put(f"/api/servers/{sid}/trex-config", json={"config": {**LOOPBACK, "c": 2}})
    assert r.json()["config_pending"] is True  # at once, without asking the daemon again
    assert state(client, sid)["config_pending"] is True

    r = client.post(f"/api/servers/{sid}/daemon/restart", json={})
    assert r.status_code == 200, r.text
    s = r.json()
    assert s["connected"] and s["daemon_status"]["mode"] == "ASTF"  # the mode it ran in
    assert s["config_pending"] is False
    assert "c: 2" in FAKE_STARTED_CFG[HOST]
    messages = [e["message"] for e in client.get("/api/events").json()]
    assert "TRex stopped" in messages and "TRex started in ASTF mode" in messages


def test_host_file_then_gui_config_is_pending(client):
    sid = client.post("/api/servers", json={"name": "lab", "host": HOST, "daemon": {}}).json()["id"]
    client.post(f"/api/servers/{sid}/daemon/start", json={"mode": "STL", "connect": False})
    client.get(f"/api/servers/{sid}/daemon")
    assert state(client, sid)["config_pending"] is False
    client.put(f"/api/servers/{sid}/trex-config", json={"config": LOOPBACK})
    assert state(client, sid)["config_pending"] is True
    r = client.post(f"/api/servers/{sid}/daemon/restart", json={"connect": False})
    assert r.status_code == 200, r.text
    assert r.json()["config_pending"] is False and not r.json()["connected"]
    assert FAKE_STARTED_SOURCE[HOST] == "gui"


def test_restart_needs_a_reachable_daemon(client):
    sid = client.post(
        "/api/servers", json={"name": "x", "host": "nodaemon.trex.test", "daemon": {}}
    ).json()["id"]
    r = client.post(f"/api/servers/{sid}/daemon/restart", json={})
    assert r.status_code == 502 and r.json()["code"] == "daemon_unreachable"
    sid2 = client.post("/api/servers", json={"name": "y", "host": "plain.test"}).json()["id"]
    assert client.post(f"/api/servers/{sid2}/daemon/restart", json={}).status_code == 409
