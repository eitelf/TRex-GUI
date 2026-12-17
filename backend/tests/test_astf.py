"""ASTF (#8): counter mapping (shapes recorded from TRex v3.08), automatic mode selection on
connect, and the ASTF API on the simulated server."""

from __future__ import annotations

import time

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


# --- #28: ASTF stats must not depend on acquired ports -------------------------------------
class _StubAstfClient:
    """Mimics the ASTF client: without ports, get_stats uses the acquired ones (none here)."""

    def __init__(self):
        self.pushed: list[tuple[int, int]] = []
        self.service_calls: list[dict] = []
        self.filtered = {0: False, 1: False}

    def is_connected(self):
        return True

    def get_port_count(self):
        return 2

    def get_profiles_state(self):
        return {"_": "STATE_IDLE"}

    def get_stats(self, ports=None):
        if not ports:
            raise RuntimeError("action requires at least one port")
        return RAW


def test_astf_stats_without_acquired_ports():
    from trex_gui.adapter.astf import ASTFAdapter

    a = ASTFAdapter()
    a._client = _StubAstfClient()
    assert a.get_astf_stats().client.connects == 33  # all ports asked for explicitly


# --- #29: LLDP/CDP on ASTF: fast start, server-wide service mode ---------------------------
class _StubPort:
    def __init__(self, client, pid):
        self.c, self.pid = client, pid

    def is_acquired(self):
        return True

    def is_service_mode_on(self):
        return False

    def is_service_filtered_mode_on(self):
        return self.c.filtered[self.pid]


class _StubDiscoveryClient(_StubAstfClient):
    def get_port(self, pid):
        return _StubPort(self, pid)

    def set_service_mode(self, ports, enabled, filtered, mask=None):
        self.service_calls.append({"ports": ports, "filtered": filtered})
        for p in self.filtered:  # ASTF: one switch for the whole server
            self.filtered[p] = filtered

    def get_capture_status(self):
        return {7: {}} if getattr(self, "capturing", False) else {}

    def start_capture(self, **kw):
        self.capturing = True
        return {"id": 7}

    def stop_capture(self, cid):
        self.capturing = False

    def fetch_capture_packets(self, cid, out, pkt_count=1000):
        pass

    def get_port_info(self, ports):
        return [{"src_mac": f"02:00:00:00:00:0{p}"} for p in ports]

    def get_server_version(self):
        return {"version": "v3.08"}

    def push_packets(self, pkts, ports):
        self.pushed.append((ports[0], len(pkts)))


def _astf_with_stub(monkeypatch):
    from trex_gui.adapter import astf, stl

    monkeypatch.setattr(stl, "_packet_buffer", lambda: lambda f, **kw: f)
    a = astf.ASTFAdapter()
    a._client = _StubDiscoveryClient()
    return a


def test_astf_discovery_fast_start_then_every_30s(monkeypatch):
    from trex_gui.adapter import DiscoveryIdentity, stl

    clock = [1000.0]
    monkeypatch.setattr(stl.time, "time", lambda: clock[0])
    a = _astf_with_stub(monkeypatch)
    ident = DiscoveryIdentity(system_name="Lab")
    sent = []
    for _ in range(8):  # one bridge tick every 2 s
        a.sync_discovery([0, 1], ident)
        sent.append(len(a._client.pushed))
        clock[0] += 2
    # 4 fast-start advertisements per port (LLDP + CDP each), then quiet until 30 s
    assert sent == [2, 4, 6, 8, 8, 8, 8, 8]
    assert all(n == 2 for _, n in a._client.pushed)  # one LLDP + one CDP frame
    clock[0] += 30
    a.sync_discovery([0, 1], ident)
    assert len(a._client.pushed) == 10


def test_astf_service_mode_is_server_wide(monkeypatch):
    from trex_gui.adapter import DiscoveryIdentity

    a = _astf_with_stub(monkeypatch)
    c = a._client
    ident = DiscoveryIdentity()
    a.sync_discovery([0, 1], ident)
    assert c.service_calls == [{"ports": [0], "filtered": True}]  # one call covers both
    a.sync_discovery([1], ident)  # port 0 off, port 1 still on: mode must stay
    assert c.filtered == {0: True, 1: True} and len(c.service_calls) == 1
    a.sync_discovery([], ident)  # last one off: leave the mode we set
    assert c.filtered == {0: False, 1: False}
    assert c.service_calls[-1]["filtered"] is False


# --- #42: af_packet ports need promiscuous mode, or the kernel drops LLDP/CDP --------------
class _StubAfPacketClient(_StubDiscoveryClient):
    def __init__(self, driver="net_af_packet", prom="off"):
        super().__init__()
        self.driver, self.prom = driver, {0: prom, 1: prom}
        self.attr_calls: list[tuple[list[int], bool]] = []

    def get_port_info(self, ports):
        return [
            {
                "src_mac": f"02:00:00:00:00:0{p}",
                "driver": self.driver,
                "prom": self.prom[p],
                "is_prom_supported": True,
            }
            for p in ports
        ]

    def release(self):
        pass

    def set_port_attr(self, ports, promiscuous):
        self.attr_calls.append((ports, promiscuous))
        for p in ports:
            self.prom[p] = "on" if promiscuous else "off"


def _with(monkeypatch, client):
    a = _astf_with_stub(monkeypatch)
    a._client = client
    return a


def test_af_packet_discovery_sets_and_clears_promiscuous(monkeypatch):
    from trex_gui.adapter import DiscoveryIdentity

    c = _StubAfPacketClient()
    a = _with(monkeypatch, c)
    ident = DiscoveryIdentity()
    for _ in range(3):  # set once, not on every tick
        a.sync_discovery([0, 1], ident)
    assert c.attr_calls == [([0], True), ([1], True)]
    a.sync_discovery([1], ident)  # port 0 off: back to the old mode
    assert c.prom == {0: "off", 1: "on"}
    a.release([1])
    assert c.prom == {0: "off", 1: "off"}


def test_promiscuous_heals_after_a_reset(monkeypatch):
    from trex_gui.adapter import DiscoveryIdentity

    c = _StubAfPacketClient()
    a = _with(monkeypatch, c)
    ident = DiscoveryIdentity()
    a.sync_discovery([0], ident)
    c.prom[0], c.capturing = "off", False  # someone resets the port: no capture, mode off
    a.sync_discovery([0], ident)
    assert c.attr_calls == [([0], True), ([0], True)] and c.prom[0] == "on"


def test_promiscuous_left_alone_on_dpdk_ports_and_when_already_on(monkeypatch):
    from trex_gui.adapter import DiscoveryIdentity

    for c in (_StubAfPacketClient(driver="net_ixgbe"), _StubAfPacketClient(prom="on")):
        a = _with(monkeypatch, c)
        a.sync_discovery([0, 1], DiscoveryIdentity())
        a.sync_discovery([], DiscoveryIdentity())
        assert c.attr_calls == []  # not ours: not set, not cleared


def test_astf_start_clears_the_counters_first(client, tmp_path):
    """#43: a new ASTF run starts with zero flow counters, not with the old run's errors."""
    sid, _ = _connect(client, "trex-astf.lab")
    base = f"/api/servers/{sid}"
    client.post(f"{base}/ports/acquire", json={"ports": [0]})
    prof = tmp_path / "http_simple.py"
    prof.write_text("def register():\n    pass\n", encoding="utf-8")
    client.post(f"{base}/traffic/profile", json={"path": str(prof), "ports": [0, 1]})
    client.post(f"{base}/astf/start", json={"mult": 50})
    time.sleep(0.3)
    client.post(f"{base}/traffic/stop", json={"ports": [0, 1]})
    before = client.get(f"{base}/astf/stats").json()["client"]["connects"]
    assert before > 2
    assert client.post(f"{base}/astf/start", json={"mult": 1}).status_code == 204
    assert client.get(f"{base}/astf/stats").json()["client"]["connects"] < before
    msgs = [e["message"] for e in client.get("/api/events").json()]
    assert "Counters cleared before the start (all ports)" in msgs


# --- #52: DPDK ports without --software: TRex refuses filtered service mode ----------------
class TRexError(Exception):  # the name is what the adapter's error translation looks at
    pass


class _StubNoSoftwareClient(_StubDiscoveryClient):
    software = False

    tries = 0

    def set_service_mode(self, ports, enabled, filtered, mask=None):
        self.tries += 1
        if filtered and not self.software:
            raise TRexError("TRex must be at --software mode for filtered service!")
        super().set_service_mode(ports, enabled, filtered, mask)


def test_discovery_without_software_mode_says_why(monkeypatch):
    """TRex not started by the daemon: try once; when TRex refuses, the ports show "not
    available" (also when not acquired) until the next connection."""
    from trex_gui.adapter import DiscoveryIdentity, stl

    a = _astf_with_stub(monkeypatch)
    c = a._client = _StubNoSoftwareClient()  # DPDK ports (driver not af_packet)
    a.sync_discovery([0, 1], DiscoveryIdentity())  # no error
    d = a._disc
    assert d.needs_software and d.active == set() and d.note == {}
    assert c.pushed == [] and not getattr(c, "capturing", False)
    fields = d.port_fields(0, a._discovery_possible(0))
    assert fields["discovery_available"] is False and fields["discovery"] is False
    assert fields["discovery_note"] == "not available"
    assert "Software mode" in fields["discovery_hint"]
    assert c.tries == 1  # port 1 is not tried after port 0 was refused
    a.sync_discovery([0, 1], DiscoveryIdentity())  # not tried again on every tick
    assert c.tries == 1 and a._disc.note == {}
    # TRex restarted with --software: the GUI connects again (new state), discovery starts
    c.software = True
    a._disc = stl._DiscoveryState()
    a.sync_discovery([0, 1], DiscoveryIdentity())
    assert a._disc.active == {0, 1} and c.pushed
    assert a._disc.port_fields(0, a._discovery_possible(0))["discovery_hint"] is None


def test_daemon_says_no_software_mode_dpdk_ports_not_available(monkeypatch):
    """#52: known from the daemon: no try at all, no "acquire the port" note."""
    from trex_gui.adapter import DiscoveryIdentity

    a = _astf_with_stub(monkeypatch)
    c = a._client = _StubNoSoftwareClient()
    a.set_software_mode(False)
    a.sync_discovery([0, 1], DiscoveryIdentity())
    assert c.tries == 0 and a._disc.note == {}
    assert a._discovery_possible(0) is False
    a.set_software_mode(True)
    c.software = True
    a.sync_discovery([0, 1], DiscoveryIdentity())
    assert a._disc.active == {0, 1}


def test_af_packet_ports_always_available(monkeypatch):
    a = _astf_with_stub(monkeypatch)
    a.set_software_mode(False)
    assert a._discovery_possible(0, "net_af_packet") is True
    assert a._discovery_possible(1, "net_e1000_igb") is False
    assert a._discovery_possible(5) is True  # driver not known yet


def test_software_mode_from_daemon_status():
    from trex_gui.adapter.daemon import DaemonStatus, software_mode

    def st(running, command):
        return DaemonStatus(reachable=True, running=running, command=command)

    assert software_mode(None) is None
    assert software_mode(st(False, None)) is None
    assert software_mode(st(True, "./_t-rex-64 -i --software --cfg x.yaml")) is True
    assert software_mode(st(True, "./_t-rex-64 -i --cfg x.yaml")) is False


def test_other_service_mode_errors_still_raise(monkeypatch):
    import pytest

    from trex_gui.adapter import DiscoveryIdentity
    from trex_gui.adapter.errors import TrexGuiError

    class _Broken(_StubDiscoveryClient):
        def set_service_mode(self, ports, enabled, filtered, mask=None):
            raise TRexError("port is not owned")

    a = _astf_with_stub(monkeypatch)
    a._client = _Broken()
    with pytest.raises(TrexGuiError):
        a.sync_discovery([0], DiscoveryIdentity())
