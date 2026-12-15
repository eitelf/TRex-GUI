"""Host network from DHCP (#49, #50): the helper's JSON, the per-port verdicts, the helper's
parsers, and the API (host network, port IPv4, NTP servers from DHCP)."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from trex_gui import hostnet
from trex_gui.adapter import FakeAstfAdapter, FakeTrexAdapter
from trex_gui.adapter.fake import FAKE_TREX, FakeDaemon, fake_host_netinfo
from trex_gui.adapter.models import PortInfo
from trex_gui.service.api import BridgeSettings, create_app

HELPER = Path(__file__).resolve().parents[2] / "deploy" / "linux" / "trex-host-netinfo"
NOW = 1_700_000_000.0


def helper():
    loader = importlib.machinery.SourceFileLoader("trex_host_netinfo", str(HELPER))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def iface(name, mac, addr=None, prefix=25, dynamic=True, gw="172.20.113.129", ntp=(), ai=0):
    return {
        "name": name,
        "mac": mac,
        "state": "UP",
        "ipv4": [{"address": addr, "prefix": prefix, "dynamic": dynamic, "valid_lft": 100}]
        if addr
        else [],
        "gateway": gw if addr else None,
        "dhcp": {"server": "172.20.101.5", "routers": [gw], "ntp_servers": list(ntp)}
        if addr and dynamic
        else None,
        "arp_ignore": ai,
        "arp_announce": 0,
    }


def doc(*ifaces, at=NOW):
    return json.dumps(
        {"version": 1, "hostname": "trex-01", "collected_at": at, "interfaces": ifaces}
    )


def port(pid, mac, driver="net_af_packet", ip=None):
    return PortInfo(port_id=pid, driver=driver, src_mac=mac, src_ipv4=ip)


# --- the helper's JSON ----------------------------------------------------------------------
def test_parse_collects_ntp_servers_and_marks_old_data():
    net = hostnet.parse(
        doc(
            iface("mgmt", "aa:00:00:00:00:01", "10.0.0.5", 24, ntp=["10.0.0.1", "10.0.0.2"]),
            iface("t0", "aa:00:00:00:00:02", "172.20.113.143", ntp=["10.0.0.2"]),
        ),
        now=NOW + 10,
    )
    assert net.available and not net.stale and net.hostname == "trex-01"
    assert net.ntp_servers == ["10.0.0.1", "10.0.0.2"]
    assert [(n.address, n.interface) for n in hostnet.ntp_servers(net, "TRex-01")] == [
        ("10.0.0.1", "mgmt"),
        ("10.0.0.2", "mgmt"),
        ("10.0.0.2", "t0"),
    ]
    assert hostnet.parse(doc(at=NOW), now=NOW + 301).stale


@pytest.mark.parametrize(
    ("text", "why"),
    [("{", "not JSON"), ('{"version": 2}', "unknown format"), ("[]", "unknown format")],
)
def test_parse_rejects_bad_data(text, why):
    net = hostnet.parse(text)
    assert not net.available and why in (net.error or "")


# --- verdicts per TRex port -----------------------------------------------------------------
def test_af_packet_port_with_dhcp_lease_is_usable_and_warns_about_arp_flux():
    net = hostnet.parse(
        doc(
            iface("enp130s0f0", "00:0E:1E:15:C3:50", "172.20.113.143"),
            iface("enp130s0f1", "00:0e:1e:15:c3:58", "172.20.113.141"),
        ),
        now=NOW,
    )
    v0, v1 = hostnet.port_verdicts(
        net,
        [port(0, "00:0e:1e:15:c3:50"), port(1, "00:0e:1e:15:c3:58", ip="172.20.113.141")],
    )
    assert v0.usable and v0.dhcp and v0.interface == "enp130s0f0"
    assert (v0.ipv4, v0.prefix, v0.gateway) == ("172.20.113.143", 25, "172.20.113.129")
    assert "DHCP lease" in v0.reason and not v0.in_use
    assert any("ARP flux" in w and "enp130s0f1" in w for w in v0.warnings)
    assert v1.in_use


def test_arp_ignore_on_both_interfaces_removes_the_flux_warning():
    net = hostnet.parse(
        doc(
            iface("a", "aa:00:00:00:00:01", "172.20.113.143", ai=1),
            iface("b", "aa:00:00:00:00:02", "172.20.113.141", ai=1),
        ),
        now=NOW,
    )
    (v,) = hostnet.port_verdicts(net, [port(0, "aa:00:00:00:00:01")])
    assert v.usable and v.warnings == []


def test_ports_that_cannot_use_the_host_address():
    net = hostnet.parse(
        doc(
            iface("noip", "aa:00:00:00:00:01"),
            iface("static", "aa:00:00:00:00:02", "192.0.2.9", 24, dynamic=False),
            iface("dpdk-but-linux", "aa:00:00:00:00:03", "192.0.3.9", 24),
        ),
        now=NOW,
    )
    v = hostnet.port_verdicts(
        net,
        [
            port(0, "aa:00:00:00:00:01"),
            port(1, "aa:00:00:00:00:02"),
            port(2, "aa:00:00:00:00:03", driver="net_ixgbe"),
            port(3, "aa:00:00:00:00:99", driver="net_i40e"),
            port(4, "aa:00:00:00:00:98"),
        ],
    )
    assert not v[0].usable and "no IPv4 address" in v[0].reason
    assert v[1].usable and not v[1].dhcp and any("static" in w for w in v[1].warnings)
    assert not v[2].usable and "DPDK" in v[2].reason and v[2].ipv4 == "192.0.3.9"
    assert not v[3].usable and "DPDK" in v[3].reason and v[3].interface is None
    assert not v[4].usable and "no interface with this MAC" in v[4].reason


def test_old_data_and_missing_gateway_are_warnings():
    data = json.loads(doc(iface("a", "aa:00:00:00:00:01", "10.1.1.1", 24), at=NOW))
    data["interfaces"][0]["gateway"] = None
    data["interfaces"][0]["dhcp"]["routers"] = []
    net = hostnet.parse(json.dumps(data), now=NOW + 999)
    (v,) = hostnet.port_verdicts(net, [port(0, "aa:00:00:00:00:01")])
    assert v.usable and v.gateway is None
    assert any("No gateway" in w for w in v.warnings)
    assert any("old" in w for w in v.warnings)


# --- the helper on the host -----------------------------------------------------------------
NMCLI = """DHCP4.OPTION[1]:dhcp_client_identifier = 01:00:0e:1e:15:c3:50
DHCP4.OPTION[2]:dhcp_lease_time = 14400
DHCP4.OPTION[3]:dhcp_server_identifier = 172.20.101.5
DHCP4.OPTION[5]:domain_name_servers = 172.20.101.5 172.20.101.6
DHCP4.OPTION[7]:ip_address = 172.20.113.143
DHCP4.OPTION[17]:requested_ntp_servers = 1
DHCP4.OPTION[18]:ntp_servers = 172.20.100.1 172.20.100.2
DHCP4.OPTION[25]:routers = 172.20.113.129
"""

NETWORKD = """# This is private data. Do not parse.
ADDRESS=10.0.0.7
NETMASK=255.255.255.0
ROUTER=10.0.0.1
SERVER_ADDRESS=10.0.0.2
NTP=10.0.0.3 10.0.0.4
DNS=10.0.0.2
LIFETIME=3600
"""

DHCLIENT = """lease {
  interface "eth1";
  fixed-address 10.9.9.9;
  option routers 10.9.9.1;
}
lease {
  interface "eth0";
  fixed-address 10.0.0.8;
  option dhcp-lease-time 600;
  option routers 10.0.0.1;
  option dhcp-server-identifier 10.0.0.2;
  option ntp-servers 10.0.0.3,10.0.0.4;
  option domain-name-servers 10.0.0.2;
}
"""


def test_helper_reads_networkmanager_networkd_and_dhclient():
    h = helper()
    assert h.dhcp_from_nmcli(NMCLI) == {
        "server": "172.20.101.5",
        "routers": ["172.20.113.129"],
        "ntp_servers": ["172.20.100.1", "172.20.100.2"],
        "dns": ["172.20.101.5", "172.20.101.6"],
        "lease_time": 14400,
    }
    assert h.dhcp_from_nmcli("DHCP4.OPTION[1]:requested_ntp_servers = 1\n") is None
    nd = h.dhcp_from_networkd(NETWORKD)
    assert nd["ntp_servers"] == ["10.0.0.3", "10.0.0.4"] and nd["server"] == "10.0.0.2"
    dc = h.dhcp_from_dhclient(DHCLIENT, "eth0")
    assert dc["ntp_servers"] == ["10.0.0.3", "10.0.0.4"] and dc["lease_time"] == 600
    assert h.dhcp_from_dhclient(DHCLIENT, "eth9") is None


def test_helper_document_is_what_the_bridge_reads():
    h = helper()
    addrs = [
        {"ifindex": 1, "ifname": "lo", "link_type": "loopback", "addr_info": []},
        {
            "ifindex": 2,
            "ifname": "enp130s0f0",
            "address": "00:0e:1e:15:c3:50",
            "operstate": "UP",
            "link_type": "ether",
            "addr_info": [
                {
                    "family": "inet",
                    "local": "172.20.113.143",
                    "prefixlen": 25,
                    "dynamic": True,
                    "valid_life_time": 14000,
                },
                {"family": "inet6", "local": "fe80::1", "prefixlen": 64},
            ],
        },
        {
            "ifindex": 3,
            "ifname": "enp1s0f1",
            "address": "74:26:ac:c9:d4:c5",
            "operstate": "DOWN",
            "link_type": "ether",
            "addr_info": [
                {
                    "family": "inet",
                    "local": "192.0.2.1",
                    "prefixlen": 24,
                    "valid_life_time": 4294967295,
                },
            ],
        },
    ]
    routes = [{"dst": "default", "gateway": "172.20.113.129", "dev": "enp130s0f0"}]
    data = h.build(
        addrs,
        routes,
        {"enp130s0f0": h.dhcp_from_nmcli(NMCLI)},
        sysctl=lambda i, k: 1 if k == "arp_ignore" else 2,
        hostname="TRex-01",
        now=NOW,
    )
    assert [i["name"] for i in data["interfaces"]] == ["enp130s0f0", "enp1s0f1"]
    assert data["interfaces"][1]["ipv4"][0] == {
        "address": "192.0.2.1",
        "prefix": 24,
        "dynamic": False,
        "valid_lft": None,
    }
    net = hostnet.parse(json.dumps(data), now=NOW)
    assert net.available and net.ntp_servers == ["172.20.100.1", "172.20.100.2"]
    assert net.interfaces[0].gateway == "172.20.113.129"
    assert (net.interfaces[0].arp_ignore, net.interfaces[0].arp_announce) == (1, 2)


def test_helper_writes_both_files(tmp_path, monkeypatch):
    h = helper()
    monkeypatch.setattr(h, "collect", lambda: {"version": 1, "interfaces": []})
    files, local = tmp_path / "trex_files", tmp_path / "run" / "netinfo.json"
    assert h.main(["--files-dir", str(files), "--local-file", str(local)]) == 0
    assert json.loads((files / "host_netinfo.json").read_text())["version"] == 1
    assert local.stat().st_mode & 0o777 == 0o644
    assert not list(files.glob(".host_netinfo.*"))  # no temporary file left


# --- API ------------------------------------------------------------------------------------
HOST = "lab1.trex.test"


@pytest.fixture
def client(tmp_path):
    FAKE_TREX.clear()
    FAKE_TREX[HOST] = "STL"
    local = tmp_path / "trex-host-netinfo.json"
    data = fake_host_netinfo()
    data["interfaces"][0]["dhcp"]["ntp_servers"] = ["192.0.2.124"]
    local.write_text(json.dumps(data))
    app = create_app(
        lambda: FakeTrexAdapter(port_count=2),
        BridgeSettings(host_netinfo_file=local),
        {"ASTF": lambda: FakeAstfAdapter(port_count=2)},
        FakeDaemon,
    )
    with TestClient(app) as c:
        yield c
    FAKE_TREX.clear()


def add(c, host=HOST, daemon=True):
    body = {"name": host, "host": host, **({"daemon": {}} if daemon else {})}
    r = c.post("/api/servers", json=body)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_host_network_before_and_after_connect(client):
    sid = add(client)
    r = client.get(f"/api/servers/{sid}/host-network")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["network"]["available"] and body["ports"] == []  # not connected yet
    assert [i["name"] for i in body["network"]["interfaces"]] == ["eth0", "enp1s0f0", "enp1s0f1"]
    assert client.post(f"/api/servers/{sid}/connect").status_code == 200
    ports = client.get(f"/api/servers/{sid}/host-network").json()["ports"]
    assert [(p["port_id"], p["interface"], p["ipv4"], p["usable"]) for p in ports] == [
        (0, "enp1s0f0", "198.51.100.11", True),
        (1, "enp1s0f1", "198.51.100.12", True),
    ]
    assert any("ARP flux" in w for w in ports[0]["warnings"])


def test_host_network_without_helper_or_daemon(client):
    sid = add(client, host="nohostnet.trex.test")
    net = client.get(f"/api/servers/{sid}/host-network").json()["network"]
    assert not net["available"] and "trex-host-netinfo" in net["error"]
    sid2 = add(client, host="nodaemon.trex.test")
    assert client.get(f"/api/servers/{sid2}/host-network").status_code == 502
    sid3 = add(client, host="plain.trex.test", daemon=False)
    assert client.get(f"/api/servers/{sid3}/host-network").status_code == 409


def test_use_the_host_address_for_a_port(client):
    sid = add(client)
    client.post(f"/api/servers/{sid}/connect")
    body = {"port": 0, "src_ipv4": "198.51.100.11", "dst_ipv4": "198.51.100.1"}
    r = client.post(f"/api/servers/{sid}/ports/ipv4", json=body)
    assert r.status_code == 409  # the port is not acquired
    client.post(f"/api/servers/{sid}/ports/acquire", json={"ports": [0]})
    assert client.post(f"/api/servers/{sid}/ports/ipv4", json=body).status_code == 204
    ports = client.get(f"/api/servers/{sid}/ports").json()
    assert ports[0]["src_ipv4"] == "198.51.100.11"
    v = client.get(f"/api/servers/{sid}/host-network").json()["ports"][0]
    assert v["in_use"]
    events = client.get("/api/events").json()
    assert any(
        "Port 0: IPv4 address 198.51.100.11, next hop 198.51.100.1" in e["message"] for e in events
    )
    bad = {"port": 0, "src_ipv4": "300.1.1.1", "dst_ipv4": "198.51.100.1"}
    assert client.post(f"/api/servers/{sid}/ports/ipv4", json=bad).status_code == 422


def test_ntp_servers_from_dhcp_of_the_gui_host_and_the_trex_hosts(client):
    add(client)
    add(client, host="nohostnet.trex.test")  # no data: left out
    add(client, host="nodaemon.trex.test")  # daemon down: left out
    add(client, host="plain.trex.test", daemon=False)  # no daemon: not asked
    r = client.get("/api/timeref/dhcp-ntp")
    assert r.status_code == 200, r.text
    assert [(n["address"], n["host"], n["interface"]) for n in r.json()] == [
        ("192.0.2.124", "GUI server", "eth0"),
        ("192.0.2.123", HOST, "eth0"),
    ]
