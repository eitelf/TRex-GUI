"""Host network data from DHCP (#49, #50, D-043).

The TRex daemon cannot tell the IP addresses or DHCP leases of the TRex host. A small helper
on each host (``deploy/linux/trex-host-netinfo``, a systemd timer) writes them as JSON:

- into the daemon's files folder (``/tmp/trex_files/host_netinfo.json``): the bridge reads it
  with the daemon's ``get_file`` (API only, D-001), also from a remote TRex host;
- into ``/run/trex-host-netinfo.json`` (readable by all): the bridge reads the GUI host's own
  copy as a plain file, for the NTP servers of the time reference (#39).

This module reads that JSON and decides, per TRex port, if the host's IP address of the same
interface can be the port's IP address for traffic (#50).
"""

from __future__ import annotations

import ipaddress
import json
import time
from collections.abc import Sequence
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from .adapter.models import PortInfo

HOSTNET_FILE = "host_netinfo.json"  # name in the daemon's files folder
LOCAL_HOSTNET_FILE = "/run/trex-host-netinfo.json"  # the GUI host's own copy
STALE_AFTER = 300.0  # seconds: the helper writes every 30 s
AF_PACKET_DRIVER = "net_af_packet"


class HostIpv4(BaseModel):
    address: str
    prefix: int = Field(ge=0, le=32)
    dynamic: bool = False  # the kernel's "dynamic" flag: a DHCP client set it (has a lifetime)
    valid_lft: int | None = None  # seconds left; None = forever


class HostDhcp(BaseModel):
    """The options of the DHCP lease of one interface."""

    server: str | None = None  # option 54
    routers: list[str] = []  # option 3
    ntp_servers: list[str] = []  # option 42
    dns: list[str] = []  # option 6
    lease_time: int | None = None  # option 51, seconds


class HostInterface(BaseModel):
    name: str
    mac: str | None = None
    state: str | None = None  # UP / DOWN / UNKNOWN (operstate)
    ipv4: list[HostIpv4] = []
    gateway: str | None = None  # default route of this interface
    dhcp: HostDhcp | None = None
    arp_ignore: int | None = None  # effective: max(all, interface)
    arp_announce: int | None = None


class HostNetwork(BaseModel):
    """What the helper on a host reported. ``available`` false: no data (helper missing)."""

    available: bool = False
    error: str | None = None
    hostname: str | None = None
    collected_at: float | None = None
    stale: bool = False  # older than STALE_AFTER: the helper may not run any more
    interfaces: list[HostInterface] = []
    ntp_servers: list[str] = []  # all NTP servers from DHCP, first seen first


class PortHostIp(BaseModel):
    """Can the TRex port send with the host's IP address of its interface? (#50)"""

    port_id: int
    interface: str | None = None
    mac: str | None = None
    ipv4: str | None = None
    prefix: int | None = None
    dhcp: bool = False  # the address comes from DHCP
    gateway: str | None = None
    usable: bool = False
    reason: str
    warnings: list[str] = []
    in_use: bool = False  # the TRex port has this address already


class HostNetworkView(BaseModel):
    network: HostNetwork
    ports: list[PortHostIp] = []  # empty while the GUI is not connected to TRex


class DhcpNtpServer(BaseModel):
    """An NTP server that a DHCP server gave to a host (#49)."""

    address: str
    host: str  # "GUI server" or the name of the TRex server entry
    interface: str


def unavailable(message: str) -> HostNetwork:
    return HostNetwork(available=False, error=message)


def parse(text: str | bytes, now: float | None = None) -> HostNetwork:
    """The helper's JSON as a HostNetwork; bad data gives ``available=False`` and why."""
    if isinstance(text, bytes):
        text = text.decode("utf-8", errors="replace")
    try:
        raw: Any = json.loads(text)
    except json.JSONDecodeError as e:
        return unavailable(f"the host network data is not JSON ({e.msg})")
    if not isinstance(raw, dict) or raw.get("version") != 1:
        return unavailable("the host network data has an unknown format (helper version?)")
    try:
        net = HostNetwork(
            available=True,
            hostname=raw.get("hostname"),
            collected_at=raw.get("collected_at"),
            interfaces=raw.get("interfaces") or [],
        )
    except ValidationError as e:
        return unavailable(f"the host network data is not valid ({e.error_count()} errors)")
    now = time.time() if now is None else now
    net.stale = net.collected_at is None or now - net.collected_at > STALE_AFTER
    seen: list[str] = []
    for i in net.interfaces:
        for s in i.dhcp.ntp_servers if i.dhcp else []:
            if s not in seen:
                seen.append(s)
    net.ntp_servers = seen
    return net


def ntp_servers(net: HostNetwork, host: str) -> list[DhcpNtpServer]:
    out: list[DhcpNtpServer] = []
    for i in net.interfaces:
        for s in i.dhcp.ntp_servers if i.dhcp else []:
            out.append(DhcpNtpServer(address=s, host=host, interface=i.name))
    return out


def _norm_mac(mac: str | None) -> str | None:
    return mac.lower().replace("-", ":") if mac else None


def _network(a: HostIpv4) -> ipaddress.IPv4Network | None:
    try:
        return ipaddress.IPv4Interface(f"{a.address}/{a.prefix}").network
    except ValueError:
        return None


def _arp_flux(net: HostNetwork, iface: HostInterface, addr: HostIpv4) -> str | None:
    """Two interfaces of the host in one subnet: with arp_ignore=0 Linux answers ARP for the
    address of one interface also on the other one ("ARP flux")."""
    subnet = _network(addr)
    if subnet is None:
        return None
    others = [
        o.name
        for o in net.interfaces
        if o.name != iface.name and any(_network(x) == subnet for x in o.ipv4)
    ]
    if not others:
        return None
    if (iface.arp_ignore or 0) >= 1 and all(
        (o.arp_ignore or 0) >= 1 for o in net.interfaces if o.name in others
    ):
        return None
    return (
        f"{', '.join(others)} is in the same subnet {subnet}: Linux can answer ARP for "
        f"{addr.address} also on {others[0]} (ARP flux). Set arp_ignore=1 and "
        "arp_announce=2 on the host (refer to the wiki)."
    )


def port_verdicts(net: HostNetwork, ports: Sequence[PortInfo]) -> list[PortHostIp]:
    """Per TRex port: the host interface with the same MAC address and if its IPv4 address
    can be the port's address for traffic."""
    by_mac = {_norm_mac(i.mac): i for i in net.interfaces if i.mac}
    out: list[PortHostIp] = []
    for p in ports:
        mac = _norm_mac(p.src_mac)
        iface = by_mac.get(mac) if mac else None
        af_packet = p.driver == AF_PACKET_DRIVER
        if iface is None:
            reason = (
                "TRex uses this card with DPDK: Linux has no interface for it, so the host "
                "has no DHCP lease for this port. Give the port an address in TRex."
                if not af_packet
                else "The host data has no interface with this MAC address."
            )
            out.append(PortHostIp(port_id=p.port_id, mac=p.src_mac, reason=reason))
            continue
        base = {"port_id": p.port_id, "interface": iface.name, "mac": iface.mac}
        if not iface.ipv4:
            out.append(
                PortHostIp(
                    **base,
                    reason=f"{iface.name} has no IPv4 address on the host (no DHCP lease).",
                )
            )
            continue
        addr = next((a for a in iface.ipv4 if a.dynamic), iface.ipv4[0])
        gateway = iface.gateway or (
            iface.dhcp.routers[0] if iface.dhcp and iface.dhcp.routers else None
        )
        found = {
            **base,
            "ipv4": addr.address,
            "prefix": addr.prefix,
            "dhcp": addr.dynamic,
            "gateway": gateway,
            "in_use": p.src_ipv4 == addr.address,
        }
        if not af_packet:
            out.append(
                PortHostIp(
                    **found,
                    reason=(
                        f"TRex uses this card with DPDK ({p.driver}): Linux loses {iface.name} "
                        "when TRex starts and cannot renew the lease."
                    ),
                )
            )
            continue
        warnings: list[str] = []
        flux = _arp_flux(net, iface, addr)
        if flux:
            warnings.append(flux)
        if gateway is None:
            warnings.append("No gateway from DHCP: give the destination address yourself.")
        if not addr.dynamic:
            warnings.append("The address is static, not from DHCP.")
        if net.stale:
            warnings.append("The host data is old: the helper on the host may not run.")
        reason = (
            f"Linux keeps the {'DHCP lease' if addr.dynamic else 'address'} on {iface.name}; "
            "TRex shares the interface (af_packet), so TRex can send with this address."
        )
        out.append(PortHostIp(**found, usable=True, reason=reason, warnings=warnings))
    return out
