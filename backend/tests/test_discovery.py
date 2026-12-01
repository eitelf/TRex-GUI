"""LLDP/CDP codec (#26): our frames round-trip, and frames shaped like real switches' parse."""

import struct

from trex_gui import discovery as d

MAC = "2a:bd:4d:68:84:a0"


def test_lldp_round_trip():
    f = d.build_lldp(MAC, "Port 0", "Port 0 (uplink)", "Lab A", "TRex v3.08")
    assert f[:6] == d.LLDP_MULTICAST and f[6:12] == d.mac_bytes(MAC)
    assert struct.unpack_from("!H", f, 12)[0] == d.LLDP_ETHERTYPE
    n = d.parse_frame(f)
    assert n == d.Neighbor(
        protocol="LLDP",
        chassis_id=MAC,
        port_id="Port 0",
        port_description="Port 0 (uplink)",
        system_name="Lab A",
        system_description="TRex v3.08",
        capabilities=["station"],
        ttl=d.LLDP_TTL,
    )


def test_cdp_round_trip_and_checksum():
    f = d.build_cdp(MAC, "Lab A", "Port 1", "TRex v3.08 (TRex GUI)", "TRex")
    assert f[:6] == d.CDP_MULTICAST
    length = struct.unpack_from("!H", f, 12)[0]
    assert length == len(f) - 14  # 802.3 length field
    cdp = f[14 + 8 :]
    assert d._checksum(cdp) == 0  # a valid internet checksum sums to zero
    n = d.parse_frame(f)
    assert n is not None
    assert (n.protocol, n.system_name, n.port_id, n.platform, n.ttl) == (
        "CDP",
        "Lab A",
        "Port 1",
        "TRex",
        d.CDP_TTL,
    )
    assert n.capabilities == ["host"]


def _tlv(t: int, v: bytes) -> bytes:
    return struct.pack("!H", (t << 9) | len(v)) + v


def test_switch_style_lldp_with_vlan_tag_and_management_address():
    """Like a Cisco/Arista switch: interface-name port id, IPv4 mgmt address, bridge+router."""
    body = (
        _tlv(1, b"\x04" + bytes.fromhex("00112233aabb"))
        + _tlv(2, b"\x05" + b"\x01" + bytes([10, 0, 0, 7]))  # network-address port id
        + _tlv(3, struct.pack("!H", 120))
        + _tlv(4, b"GigabitEthernet1/0/12")
        + _tlv(5, b"sw-core-1")
        + _tlv(7, struct.pack("!HH", 0x14, 0x14))
        + _tlv(8, bytes([5, 1, 192, 168, 1, 2]) + b"\x02" + b"\x00\x00\x00\x01" + b"\x00")
        + _tlv(127, b"\x00\x80\xc2\x01\x00\x01")  # org-specific: ignored
        + _tlv(0, b"")
    )
    frame = (
        d.LLDP_MULTICAST
        + bytes.fromhex("00112233aabb")
        + b"\x81\x00\x00\x0a"  # 802.1Q, VLAN 10
        + struct.pack("!H", d.LLDP_ETHERTYPE)
        + body
    )
    n = d.parse_frame(frame)
    assert n is not None
    assert n.chassis_id == "00:11:22:33:aa:bb"
    assert n.port_id == "10.0.0.7"
    assert n.port_description == "GigabitEthernet1/0/12"
    assert n.system_name == "sw-core-1"
    assert n.capabilities == ["bridge", "router"]
    assert n.management_address == "192.168.1.2"


def test_cdp_addresses_tlv():
    addr = struct.pack("!I", 1) + bytes([1, 1, 0xCC]) + struct.pack("!H", 4) + bytes([10, 1, 1, 1])
    tlvs = (
        struct.pack("!HH", 1, 4 + 9)
        + b"sw-edge-2"
        + struct.pack("!HH", 2, 4 + len(addr))
        + addr
        + struct.pack("!HH", 3, 4 + 10)
        + b"Gi0/1 abcd"[:10]
    )
    cdp = struct.pack("!BBH", 2, 180, 0) + tlvs
    payload = b"\xaa\xaa\x03\x00\x00\x0c\x20\x00" + cdp
    frame = d.CDP_MULTICAST + bytes(6) + struct.pack("!H", len(payload)) + payload
    n = d.parse_frame(frame)
    assert n is not None and n.system_name == "sw-edge-2"
    assert n.management_address == "10.1.1.1"


def test_not_discovery_frames_and_garbage():
    assert d.parse_frame(b"") is None
    ipv4 = b"\xff" * 6 + bytes(6) + b"\x08\x00" + bytes(40)
    assert d.parse_frame(ipv4) is None
    # CDP address but not CDP's SNAP header (e.g. VTP/DTP): ignored
    other = (
        d.CDP_MULTICAST
        + bytes(6)
        + struct.pack("!H", 12)
        + b"\xaa\xaa\x03\x00\x00\x0c\x20\x04"
        + bytes(4)
    )
    assert d.parse_frame(other) is None
    # truncated TLVs must not raise
    assert d.parse_lldp(b"\x02\x07\x04") is not None


def test_neighbor_table_expires_by_ttl():
    t = d.NeighborTable()
    n = d.Neighbor(protocol="LLDP", chassis_id="x", ttl=120)
    t.update(0, n, now=1000)
    t.update(0, d.Neighbor(protocol="CDP", chassis_id="x", ttl=10), now=1000)
    t.expire(now=1050)
    assert [x.protocol for x, _ in t.get(0)] == ["LLDP"]
    t.expire(now=1121)
    assert t.get(0) == []


def test_advertisement_uses_port_name():
    lldp, cdp = d.advertisement(MAC, 3, "to DUT eth1", "Lab A", "TRex", "TRex v3.08")
    a, b = d.parse_frame(lldp), d.parse_frame(cdp)
    assert a is not None and a.port_description == "Port 3 (to DUT eth1)"
    assert (
        b is not None and b.port_id == "Port 3" and b.system_description == "TRex v3.08 (TRex GUI)"
    )
