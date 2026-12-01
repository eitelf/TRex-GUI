"""LLDP (IEEE 802.1AB) and CDP (v2) frames: build our own advertisements and parse what
neighbors send (#26). Pure Python on bytes, no scapy: TRex's scapy fork can't build its LLDP
layer, and a small codec is easy to test.

Only what the GUI shows is parsed: chassis id, port id, port description, system name and
description, management address, capabilities, TTL (LLDP) and device id, port id, platform,
software version, management address, capabilities, TTL (CDP).
"""

from __future__ import annotations

import ipaddress
import struct
from dataclasses import dataclass, field

LLDP_ETHERTYPE = 0x88CC
LLDP_MULTICAST = bytes.fromhex("0180c200000e")  # nearest bridge
CDP_MULTICAST = bytes.fromhex("01000ccccccc")
# BPF for the TRex capture: LLDP by EtherType, CDP by its multicast address
BPF_FILTER = "ether proto 0x88cc or ether dst 01:00:0c:cc:cc:cc"

ADVERTISE_INTERVAL = 30.0  # seconds, the LLDP default (msgTxInterval)
# fast start (802.1AB txFast): after discovery (re)starts, this many advertisements
# FAST_INTERVAL apart, so one lost frame doesn't hide the port for 30 s (#29)
FAST_COUNT = 4
FAST_INTERVAL = 1.0  # msgFastTx
LLDP_TTL = 120  # 4 x interval, as 802.1AB recommends
CDP_TTL = 180  # CDP default holdtime

# LLDP system capability bits (802.1AB 8.5.8) / CDP capability bits
_LLDP_CAPS = {
    0x01: "other",
    0x02: "repeater",
    0x04: "bridge",
    0x08: "wlan-ap",
    0x10: "router",
    0x20: "telephone",
    0x40: "docsis",
    0x80: "station",
}
_CDP_CAPS = {
    0x01: "router",
    0x02: "tb-bridge",
    0x04: "sr-bridge",
    0x08: "switch",
    0x10: "host",
    0x20: "igmp",
    0x40: "repeater",
}


@dataclass
class Neighbor:
    """What a neighbor told us about itself on one port."""

    protocol: str  # "LLDP" | "CDP"
    chassis_id: str | None = None
    port_id: str | None = None
    port_description: str | None = None
    system_name: str | None = None
    system_description: str | None = None
    platform: str | None = None
    management_address: str | None = None
    capabilities: list[str] = field(default_factory=list)
    ttl: int | None = None


def mac_text(b: bytes) -> str:
    return ":".join(f"{x:02x}" for x in b)


def mac_bytes(mac: str) -> bytes:
    b = bytes.fromhex(mac.replace(":", "").replace("-", ""))
    if len(b) != 6:
        raise ValueError(f"not a MAC address: {mac!r}")
    return b


# --- LLDP ----------------------------------------------------------------------------------
def _tlv(t: int, value: bytes) -> bytes:
    if len(value) > 511:
        value = value[:511]
    return struct.pack("!H", (t << 9) | len(value)) + value


def _text(s: str, limit: int = 255) -> bytes:
    return s.encode("utf-8")[:limit]


def build_lldp(
    src_mac: str,
    port_id: str,
    port_description: str,
    system_name: str,
    system_description: str,
    ttl: int = LLDP_TTL,
) -> bytes:
    mac = mac_bytes(src_mac)
    body = (
        _tlv(1, b"\x04" + mac)  # chassis id, subtype 4 = MAC address
        + _tlv(2, b"\x07" + _text(port_id))  # port id, subtype 7 = locally assigned
        + _tlv(3, struct.pack("!H", ttl))
        + _tlv(4, _text(port_description))
        + _tlv(5, _text(system_name))
        + _tlv(6, _text(system_description))
        + _tlv(7, struct.pack("!HH", 0x80, 0x80))  # capabilities: station, enabled
        + _tlv(0, b"")  # end of LLDPDU
    )
    return LLDP_MULTICAST + mac + struct.pack("!H", LLDP_ETHERTYPE) + body


def _lldp_id(value: bytes) -> str:
    """Chassis/port id: subtype byte + id (MAC subtype -> aa:bb:..)."""
    if not value:
        return ""
    sub, rest = value[0], value[1:]
    if sub in (3, 4) and len(rest) == 6:  # MAC (port subtype 3, chassis subtype 4)
        return mac_text(rest)
    if sub == 5 and len(rest) >= 5 and rest[0] in (1, 2):  # network address
        return _addr(rest[0], rest[1:])
    return rest.decode("utf-8", "replace")


def _addr(family: int, raw: bytes) -> str:
    try:
        if family == 1 and len(raw) >= 4:
            return str(ipaddress.IPv4Address(raw[:4]))
        if family == 2 and len(raw) >= 16:
            return str(ipaddress.IPv6Address(raw[:16]))
    except ValueError:
        pass
    return raw.hex()


def parse_lldp(payload: bytes) -> Neighbor:
    """``payload``: the LLDPDU after the EtherType."""
    n = Neighbor(protocol="LLDP")
    i = 0
    while i + 2 <= len(payload):
        (head,) = struct.unpack_from("!H", payload, i)
        t, length = head >> 9, head & 0x1FF
        value = payload[i + 2 : i + 2 + length]
        i += 2 + length
        if t == 0:
            break
        if t == 1:
            n.chassis_id = _lldp_id(value)
        elif t == 2:
            n.port_id = _lldp_id(value)
        elif t == 3 and len(value) >= 2:
            n.ttl = struct.unpack_from("!H", value)[0]
        elif t == 4:
            n.port_description = value.decode("utf-8", "replace")
        elif t == 5:
            n.system_name = value.decode("utf-8", "replace")
        elif t == 6:
            n.system_description = value.decode("utf-8", "replace")
        elif t == 7 and len(value) >= 4:
            _, enabled = struct.unpack_from("!HH", value)
            n.capabilities = [name for bit, name in _LLDP_CAPS.items() if enabled & bit]
        elif t == 8 and len(value) >= 2 and n.management_address is None:
            alen = value[0]  # address string length (incl. subtype byte)
            if alen >= 2 and len(value) >= 1 + alen:
                n.management_address = _addr(value[1], value[2 : 1 + alen])
    return n


# --- CDP -----------------------------------------------------------------------------------
def _checksum(data: bytes) -> int:
    """Internet checksum, as CDP uses it."""
    if len(data) % 2:
        data += b"\x00"
    s = sum(struct.unpack(f"!{len(data) // 2}H", data))
    while s >> 16:
        s = (s & 0xFFFF) + (s >> 16)
    return ~s & 0xFFFF


def _cdp_tlv(t: int, value: bytes) -> bytes:
    return struct.pack("!HH", t, len(value) + 4) + value


def build_cdp(
    src_mac: str,
    device_id: str,
    port_id: str,
    software_version: str,
    platform: str,
    ttl: int = CDP_TTL,
) -> bytes:
    tlvs = (
        _cdp_tlv(0x0001, _text(device_id))
        + _cdp_tlv(0x0003, _text(port_id))
        + _cdp_tlv(0x0004, struct.pack("!I", 0x10))  # capabilities: host
        + _cdp_tlv(0x0005, _text(software_version))
        + _cdp_tlv(0x0006, _text(platform))
    )
    header = struct.pack("!BBH", 2, ttl, 0)
    cksum = _checksum(header + tlvs)
    cdp = struct.pack("!BBH", 2, ttl, cksum) + tlvs
    llc_snap = b"\xaa\xaa\x03" + b"\x00\x00\x0c" + b"\x20\x00"
    payload = llc_snap + cdp
    return CDP_MULTICAST + mac_bytes(src_mac) + struct.pack("!H", len(payload)) + payload


def parse_cdp(payload: bytes) -> Neighbor | None:
    """``payload``: LLC/SNAP + CDP after the 802.3 length field; None if not CDP."""
    if len(payload) < 12 or payload[:8] != b"\xaa\xaa\x03\x00\x00\x0c\x20\x00":
        return None
    data = payload[8:]
    n = Neighbor(protocol="CDP", ttl=data[1])
    i = 4
    while i + 4 <= len(data):
        t, length = struct.unpack_from("!HH", data, i)
        if length < 4:
            break
        value = data[i + 4 : i + length]
        i += length
        if t == 0x0001:
            n.system_name = value.decode("utf-8", "replace")
            n.chassis_id = n.system_name
        elif t == 0x0003:
            n.port_id = value.decode("utf-8", "replace")
        elif t == 0x0004 and len(value) >= 4:
            (caps,) = struct.unpack_from("!I", value)
            n.capabilities = [name for bit, name in _CDP_CAPS.items() if caps & bit]
        elif t == 0x0005:
            n.system_description = value.decode("utf-8", "replace").strip()
        elif t == 0x0006:
            n.platform = value.decode("utf-8", "replace")
        elif t in (0x0002, 0x0016) and n.management_address is None:
            n.management_address = _cdp_address(value)
    return n


def _cdp_address(value: bytes) -> str | None:
    """First IPv4 address of a CDP Addresses TLV (NLPID 0xcc)."""
    if len(value) < 4:
        return None
    (count,) = struct.unpack_from("!I", value)
    i = 4
    for _ in range(count):
        if i + 2 > len(value):
            break
        ptype, plen = value[i], value[i + 1]
        proto = value[i + 2 : i + 2 + plen]
        i += 2 + plen
        if i + 2 > len(value):
            break
        (alen,) = struct.unpack_from("!H", value, i)
        addr = value[i + 2 : i + 2 + alen]
        i += 2 + alen
        if ptype == 1 and proto == b"\xcc" and alen == 4:
            return str(ipaddress.IPv4Address(addr))
    return None


def parse_frame(frame: bytes) -> Neighbor | None:
    """An Ethernet frame (optionally 802.1Q tagged) -> neighbor info, or None."""
    if len(frame) < 14:
        return None
    dst = frame[:6]
    (etype,) = struct.unpack_from("!H", frame, 12)
    off = 14
    if etype == 0x8100 and len(frame) >= 18:
        (etype,) = struct.unpack_from("!H", frame, 16)
        off = 18
    if etype == LLDP_ETHERTYPE:
        return parse_lldp(frame[off:])
    if dst == CDP_MULTICAST and etype <= 1500:  # 802.3 length field
        return parse_cdp(frame[off : off + etype])
    return None


class NeighborTable:
    """Neighbors per port, keyed by (protocol, chassis); entries expire after their TTL."""

    def __init__(self) -> None:
        self._by_port: dict[int, dict[tuple[str, str], tuple[Neighbor, float]]] = {}

    def update(self, port: int, n: Neighbor, now: float) -> None:
        key = (n.protocol, n.chassis_id or n.system_name or "?")
        self._by_port.setdefault(port, {})[key] = (n, now)

    def expire(self, now: float) -> None:
        for table in self._by_port.values():
            for key, (n, seen) in list(table.items()):
                if now - seen > (n.ttl or LLDP_TTL):
                    del table[key]

    def clear(self, port: int) -> None:
        self._by_port.pop(port, None)

    def get(self, port: int) -> list[tuple[Neighbor, float]]:
        return sorted(self._by_port.get(port, {}).values(), key=lambda x: x[0].protocol)


def advertisement(
    mac: str,
    port: int,
    port_name: str | None,
    system_name: str,
    system_description: str,
    version: str,
) -> list[bytes]:
    """Our LLDP and CDP frames for one TRex port: port id "Port N", the manual port name in
    the port description, the server's name as system name."""
    port_id = f"Port {port}"
    descr = f"{port_id} ({port_name})" if port_name else f"TRex {port_id}"
    return [
        build_lldp(mac, port_id, descr, system_name, system_description),
        build_cdp(mac, system_name, port_id, f"{version} (TRex GUI)", "TRex"),
    ]
