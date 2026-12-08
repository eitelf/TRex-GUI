"""TRex platform config made in the GUI (#41): model and YAML, the daemon adapter (push and
--cfg), the error mapping of daemon faults (#40) and the API with the simulated daemon."""

from __future__ import annotations

import types
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from trex_gui.adapter import FakeAstfAdapter, FakeTrexAdapter
from trex_gui.adapter import daemon as daemon_mod
from trex_gui.adapter.daemon import (
    DaemonError,
    DaemonSettings,
    DaemonUnreachableError,
    OfficialDaemon,
    classify_daemon_error,
    fault_message,
)
from trex_gui.adapter.fake import FAKE_STARTED_CFG, FAKE_TREX, FakeDaemon
from trex_gui.adapter.trex_config import (
    InvalidTrexConfigError,
    TrexConfigMissingError,
    check,
    interface_kind,
    nics_from_devices,
    parse_config,
    parse_yaml,
    render_yaml,
)
from trex_gui.service.api import BridgeSettings, create_app

LOOPBACK = {
    "version": 2,
    "interfaces": ["--vdev=net_af_packet0,iface=trex0", "--vdev=net_af_packet1,iface=trex1"],
    "c": 1,
    "port_info": [
        {"ip": "1.1.1.1", "default_gw": "2.2.2.2"},
        {"ip": "2.2.2.2", "default_gw": "1.1.1.1"},
    ],
}

# what jsonrpclib raises for a server fault: ProtocolError((code, message))
MISSING_FAULT = (
    -32603,
    'Server error: File "/opt/trex/v3.08/automation/trex_control_plane/server/trex_server.py", '
    'line 567, in _check_zmq_port | Exception: Platform config file "/etc/trex_cfg.yaml" does '
    "not exist!\n",
)


class ProtocolError(Exception):
    """Stands in for jsonrpclib.jsonrpc.ProtocolError (only the name and args matter)."""


# --- model and YAML ---------------------------------------------------------------------------
def test_render_and_parse_round_trip_keep_unknown_keys():
    cfg = parse_config({**LOOPBACK, "rx_desc": 1024, "memory": {"mbuf_64": 4096}})
    text = render_yaml(cfg)
    assert text.startswith("### TRex platform config")
    doc = yaml.safe_load(text)
    assert isinstance(doc, list) and len(doc) == 1  # the form TRex and its daemon read
    assert list(doc[0])[:3] == ["version", "interfaces", "c"]
    assert doc[0]["rx_desc"] == 1024 and doc[0]["memory"] == {"mbuf_64": 4096}
    assert parse_yaml(text) == cfg


def test_parse_accepts_mapping_and_hand_written_file():
    hand = """
- port_limit: 2
  version: 2
  interfaces: ["03:00.0", "03:00.1"]
  port_info:
      - dest_mac: 00:11:22:33:44:55
        src_mac:  00:11:22:33:44:66
      - dest_mac: 00:11:22:33:44:66
        src_mac:  00:11:22:33:44:55
  platform:
      master_thread_id: 0
      latency_thread_id: 1
      dual_if:
        - socket: 0
          threads: [2, 3]
"""
    cfg = parse_yaml(hand)
    assert cfg.port_count == 2 and cfg.platform is not None
    assert cfg.port_info is not None and cfg.port_info[0].dest_mac == "00:11:22:33:44:55"
    assert parse_config(LOOPBACK).interfaces == LOOPBACK["interfaces"]


@pytest.mark.parametrize(
    ("change", "words"),
    [
        ({"interfaces": ["03:00.0", "03:00.1", "03:00.2"]}, "even number"),
        ({"interfaces": ["03:00.0", "03:00.0"]}, "only once"),
        ({"interfaces": ["03:00.0", "$(reboot)"]}, "PCI address"),
        ({"version": 1}, "version 2"),
        ({"port_info": [{"ip": "1.1.1.1", "default_gw": "2.2.2.2"}]}, "one for each"),
        ({"port_info": [{"ip": "1.1.1.300", "default_gw": "2.2.2.2"}] * 2}, "IPv4"),
        ({"port_info": [{"ip": "1.1.1.1"}] * 2}, "default gateway"),
        ({"port_info": [{"dest_mac": "00:11:22"}] * 2}, "MAC"),
        ({"enable_zmq_pub": False}, "ZMQ publisher"),
        ({"prefix": "a b"}, "letters"),
        (
            {
                "platform": {
                    "master_thread_id": 0,
                    "latency_thread_id": 1,
                    "dual_if": [{"socket": 0, "threads": [1, 2]}],
                }
            },
            "used twice",
        ),
        (
            {
                "c": 3,
                "platform": {
                    "master_thread_id": 0,
                    "latency_thread_id": 1,
                    "dual_if": [{"socket": 0, "threads": [2, 3]}],
                },
            },
            "at least 3 threads",
        ),
    ],
)
def test_invalid_configs_are_explained(change, words):
    with pytest.raises(InvalidTrexConfigError) as err:
        parse_config({**LOOPBACK, **change})
    assert words in err.value.message


def test_parse_errors_for_files():
    with pytest.raises(InvalidTrexConfigError, match="not valid YAML"):
        parse_yaml("- version: [2")
    with pytest.raises(InvalidTrexConfigError, match="not a TRex platform config"):
        parse_yaml("hello")
    with pytest.raises(InvalidTrexConfigError, match="empty list"):
        parse_yaml("[]")


def test_ports_must_match_the_server_entry():
    cfg = parse_config(LOOPBACK)
    cfg.check_ports(4501, 4500)  # TRex defaults
    with pytest.raises(ValueError, match="zmq_rpc_port"):
        cfg.check_ports(14501, 14500)
    parse_config({**LOOPBACK, "zmq_rpc_port": 14501, "zmq_pub_port": 14500}).check_ports(
        14501, 14500
    )


def test_warnings_and_interface_kinds():
    assert [interface_kind(x) for x in ["03:00.0", "0000:82:00.1", "dummy"]] == [
        "pci",
        "pci",
        "dummy",
    ]
    assert interface_kind("--vdev=net_af_packet0,iface=trex0") == "linux"
    assert interface_kind("--vdev=net_tap0") == "custom"
    w = check(parse_config({**LOOPBACK, "c": 2})).warnings
    assert any("one queue" in x for x in w) and any("kernel" in x for x in w)
    w = check(parse_config({"interfaces": ["03:00.0", "03:00.1"]})).warnings
    assert any("port_info" in x for x in w)


def test_nics_from_the_daemon_device_list():
    raw = {
        "0000:01:00.0": {
            "Slot": "0000:01:00.0",
            "Interface": "enp1s0f0",
            "Driver_str": "igb",
            "Active": "*Active*",
            "MAC": "74:26:ac:c9:d4:c4",
            "NUMA": 0,
            "Vendor_str": "Intel Corporation",
            "Device_str": "I350 Gigabit Network Connection",
        },
        "0000:82:00.0": {
            "Slot": "0000:82:00.0",
            "Interface": "enp130s0f0",
            "Driver_str": "qlcnic",
            "Active": "",
            "NUMA": 1,
        },
        "0000:03:00.0": {"Slot": "0000:03:00.0", "Driver_str": "vfio-pci", "NUMA": -1},
    }
    mgmt, bound, qlogic = nics_from_devices(raw)
    assert mgmt.active and mgmt.dpdk_supported and mgmt.interface == "enp1s0f0"
    assert bound.dpdk_bound and bound.dpdk_supported and bound.numa is None
    assert qlogic.dpdk_supported is None and qlogic.numa == 1  # not known: use af_packet
    assert nics_from_devices("error") == []


# --- daemon faults (#40) ----------------------------------------------------------------------
def test_daemon_fault_is_an_error_not_unreachable():
    e = classify_daemon_error(ProtocolError(MISSING_FAULT), "127.0.0.1:8090")
    assert isinstance(e, DaemonError)
    assert e.message == 'Platform config file "/etc/trex_cfg.yaml" does not exist!'
    # a transport problem (HTTP level) carries no fault code: unreachable
    e = classify_daemon_error(ProtocolError(("127.0.0.1:8090/", 502, "Bad Gateway", {})), "h:1")
    assert isinstance(e, DaemonUnreachableError) and "no TRex daemon at h:1" in e.message
    # TRex's own errors: (code, message, ...)
    e = classify_daemon_error(Exception(-13, "TRex is already taken", None), "h:1")
    assert isinstance(e, DaemonError) and e.message == "TRex is already taken"
    assert fault_message("Server error: x | KeyError: 'c'") == "'c'"


# --- the real adapter with a stand-in CTRexClient ---------------------------------------------
class StubClient:
    """Records the calls OfficialDaemon makes on CTRexClient (and its ``server`` proxy)."""

    host_cfg: str | None = None  # None: /etc/trex_cfg.yaml is missing
    calls: list[tuple[str, tuple, dict]] = []
    pushed: dict[str, str] = {}
    refuse = False

    def __init__(self, host, **kw):
        self.server = types.SimpleNamespace(get_devices_info=self._devices)

    def _rec(self, name, *a, **kw):
        if StubClient.refuse:
            raise ConnectionRefusedError(111, "Connection refused")
        StubClient.calls.append((name, a, kw))

    def _devices(self):
        self._rec("get_devices_info")
        return {"0000:03:00.0": {"Slot": "0000:03:00.0", "Driver_str": "i40e", "Active": ""}}

    def get_running_status(self):
        self._rec("get_running_status")
        return {"state": types.SimpleNamespace(name="Idle"), "verbose": "TRex is Idle"}

    def get_trex_cmds(self):
        self._rec("get_trex_cmds")
        return []

    def get_trex_version(self):
        return {"Version": "v3.08"}

    def get_trex_config(self):
        self._rec("get_trex_config")
        if StubClient.host_cfg is None:
            raise Exception(
                -33, "Can't get requested file /etc/trex_cfg.yaml: [Errno 2] No such file", None
            )
        return StubClient.host_cfg

    def get_trex_files_path(self):
        return "/tmp/trex_files/"

    def push_files(self, path):
        self._rec("push_files", path)
        StubClient.pushed[Path(path).name] = Path(path).read_text()
        return True

    def start_stateless(self, **kw):
        self._rec("start_stateless", **kw)
        if "cfg" not in kw and StubClient.host_cfg is None:
            raise ProtocolError(MISSING_FAULT)


@pytest.fixture
def stub(monkeypatch):
    StubClient.calls, StubClient.pushed = [], {}
    StubClient.host_cfg, StubClient.refuse = None, False
    from trex_gui.adapter import trex_loader

    monkeypatch.setattr(
        trex_loader,
        "load_daemon_client",
        lambda path=None: types.SimpleNamespace(CTRexClient=StubClient),
    )
    return StubClient


def test_official_start_without_any_config_is_config_missing(stub):
    d = OfficialDaemon("10.0.0.5", DaemonSettings(), "gui")
    assert d.status().config == "missing"
    with pytest.raises(TrexConfigMissingError, match="guided setup"):
        d.start("ASTF")
    hc = d.host_config()
    assert not hc.present and "No such file" in (hc.error or "")
    stub.host_cfg = "- version: 2\n  interfaces: ['03:00.0', '03:00.1']\n"
    assert d.status().config == "host"
    hc = d.host_config()
    assert hc.present and hc.config is not None and hc.config.interfaces[0] == "03:00.0"
    stub.host_cfg = "- interfaces: ['03:00.0', '03:00.1', a]\n"  # shown to the user
    hc = d.host_config()
    assert hc.present and hc.config is None and "even number" in (hc.error or "")


def test_official_start_pushes_the_gui_config(stub):
    s = DaemonSettings(cores=1, trex_config=parse_config(LOOPBACK))
    d = OfficialDaemon("10.0.0.5", s, "gui")
    assert d.status().config == "gui"
    d.start("ASTF", timeout=30)
    (pushed,) = [c for c in stub.calls if c[0] == "push_files"]
    assert Path(pushed[1][0]).name == daemon_mod.PUSHED_CFG
    assert parse_yaml(stub.pushed[daemon_mod.PUSHED_CFG]) == s.trex_config
    (start,) = [c[2] for c in stub.calls if c[0] == "start_stateless"]
    assert start["cfg"] == "/tmp/trex_files/trex_gui_cfg.yaml"
    assert start["astf"] is True and start["c"] == 1 and start["user"] == "gui"
    assert [n.pci for n in d.devices()] == ["0000:03:00.0"]


def test_official_unreachable_daemon(stub):
    stub.refuse = True
    d = OfficialDaemon("10.0.0.5", DaemonSettings(), "gui")
    st = d.status()
    assert not st.reachable and "no TRex daemon at 10.0.0.5:8090" in (st.message or "")
    with pytest.raises(DaemonUnreachableError):
        d.devices()


# --- API with the simulated daemon -----------------------------------------------------------
NOCFG = "nocfg.trex.test"


@pytest.fixture
def client():
    FAKE_TREX.clear()
    FAKE_STARTED_CFG.clear()
    FAKE_TREX[NOCFG] = None  # TRex is stopped
    app = create_app(
        lambda: FakeTrexAdapter(port_count=2),
        BridgeSettings(),
        {"ASTF": lambda: FakeAstfAdapter(port_count=2)},
        FakeDaemon,
    )
    with TestClient(app) as c:
        yield c
    FAKE_TREX.clear()
    FAKE_STARTED_CFG.clear()


def add(c: TestClient, host: str = NOCFG, **extra) -> str:
    r = c.post("/api/servers", json={"name": host, "host": host, "daemon": {}, **extra})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_host_without_config_guided_setup_then_start(client):
    sid = add(client)
    st = client.get(f"/api/servers/{sid}/daemon").json()
    assert st["reachable"] and st["config"] == "missing"
    # start without a config: a clear error that opens the guided setup (not "unreachable")
    r = client.post(f"/api/servers/{sid}/daemon/start", json={"mode": "ASTF"})
    assert r.status_code == 409 and r.json()["code"] == "trex_config_missing"

    host = client.get(f"/api/servers/{sid}/trex-config/host").json()
    assert host["present"] is False
    nics = client.get(f"/api/servers/{sid}/trex-config/devices").json()
    assert [n["active"] for n in nics][:1] == [True]  # the management NIC is marked

    chk = client.post("/api/trex-config/check", json={"config": LOOPBACK}).json()
    assert "interfaces:" in chk["yaml"] and chk["warnings"]
    r = client.put(f"/api/servers/{sid}/trex-config", json={"config": chk["config"]})
    assert r.status_code == 200, r.text
    state = r.json()
    assert state["daemon"]["trex_config"]["interfaces"] == LOOPBACK["interfaces"]
    assert state["daemon_status"]["config"] == "gui"

    r = client.post(f"/api/servers/{sid}/daemon/start", json={"mode": "ASTF"})
    assert r.status_code == 200, r.text
    assert parse_yaml(FAKE_STARTED_CFG[NOCFG]).interfaces == LOOPBACK["interfaces"]
    assert any("TRex config saved" in e["message"] for e in client.get("/api/events").json())


def test_change_export_and_remove_config(client):
    sid = add(client, daemon={"trex_config": LOOPBACK})
    r = client.get(f"/api/servers/{sid}/trex-config/export")
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    assert parse_yaml(r.text).interfaces == LOOPBACK["interfaces"]
    changed = {**LOOPBACK, "c": 2}
    r = client.put(f"/api/servers/{sid}/trex-config", json={"config": changed})
    assert r.json()["daemon"]["trex_config"]["c"] == 2
    r = client.put(f"/api/servers/{sid}/trex-config", json={"config": None})
    assert r.json()["daemon"]["trex_config"] is None
    assert client.get(f"/api/servers/{sid}/trex-config/export").status_code == 409


def test_config_with_other_ports_than_the_entry_is_refused(client):
    sid = add(client, sync_port=14501, async_port=14500)
    r = client.put(f"/api/servers/{sid}/trex-config", json={"config": LOOPBACK})
    assert r.status_code == 422 and r.json()["code"] == "invalid_trex_config"
    assert "14501" in r.json()["message"]
    ok = {**LOOPBACK, "zmq_rpc_port": 14501, "zmq_pub_port": 14500}
    assert client.put(f"/api/servers/{sid}/trex-config", json={"config": ok}).status_code == 200


def test_parse_endpoint_reads_files_and_explains_errors(client):
    r = client.post("/api/trex-config/parse", content=render_yaml(parse_config(LOOPBACK)))
    assert r.status_code == 200 and r.json()["config"]["c"] == 1
    r = client.post("/api/trex-config/parse", content=b"- version: 2\n  interfaces: [a]\n")
    assert r.status_code == 422 and r.json()["code"] == "invalid_trex_config"
    assert "at least 2 ports" in r.json()["message"]
    r = client.post("/api/trex-config/check", json={"config": None})
    assert r.status_code == 422


def test_server_list_export_and_import_carry_the_config(client):
    add(client, daemon={"trex_config": {**LOOPBACK, "rx_desc": 1024}})
    doc = yaml.safe_load(client.get("/api/servers/export?format=yaml").text)
    (entry,) = doc["servers"]
    assert entry["daemon"]["trex_config"]["rx_desc"] == 1024
    entry["name"] = "copy"
    r = client.post("/api/servers/import", content=yaml.safe_dump(doc))
    assert r.status_code == 200 and r.json()["added"] == ["copy"]
    copy = next(s for s in client.get("/api/servers").json() if s["name"] == "copy")
    assert copy["daemon"]["trex_config"]["interfaces"] == LOOPBACK["interfaces"]
    # a bad config in the file: nothing is imported
    entry["name"], entry["daemon"]["trex_config"]["interfaces"] = "bad", ["x"]
    r = client.post("/api/servers/import", content=yaml.safe_dump(doc))
    assert r.status_code == 422 and "trex_config" in r.json()["message"]


def test_demo_hosts_have_a_config(client):
    sid = add(client, host="lab.trex.test")
    assert client.get(f"/api/servers/{sid}/daemon").json()["config"] == "host"
    host = client.get(f"/api/servers/{sid}/trex-config/host").json()
    assert host["present"] and host["config"]["interfaces"] == ["03:00.0", "03:00.1"]


def test_official_stop_waits_until_trex_is_gone(stub, monkeypatch):
    d = OfficialDaemon("10.0.0.5", DaemonSettings(), "gui")
    seen = iter([True, True, False])  # still listed by ps twice after force_kill
    monkeypatch.setattr(d, "status", lambda: types.SimpleNamespace(running=next(seen, False)))
    monkeypatch.setattr(daemon_mod.time, "sleep", lambda s: None)
    monkeypatch.setattr(
        stub,
        "force_kill",
        lambda self, confirm=True: stub.calls.append(("force_kill", (), {})),
        raising=False,
    )
    d.stop()
    assert [c[0] for c in stub.calls] == ["force_kill"]
    assert next(seen, "done") == "done"  # polled until TRex was gone
