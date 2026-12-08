"""TRex platform config (``trex_cfg.yaml``) made and kept by the GUI (#41).

TRex reads its ports, addresses and cores from a YAML file on the TRex host (default
``/etc/trex_cfg.yaml``). Without it TRex does not start. The GUI keeps a config per server
(in the entry's daemon settings), checks it here, and the daemon adapter pushes it to the
host before each start (``push_file`` + ``--cfg``, D-038). No SSH, no CLI (D-001).

The model knows the keys the guided editor sets and keeps every other key as it is, so a
config written by hand survives an import, an edit and an export.
"""

from __future__ import annotations

import ipaddress
import re
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from .errors import TrexGuiError

PARSE_LIMIT = 256 * 1024  # a platform config is a few hundred bytes
DEFAULT_RPC_PORT = 4501
DEFAULT_PUB_PORT = 4500

# an interface goes to DPDK as an argument: PCI address, --vdev=..., dummy
_SAFE_IFACE = re.compile(r"^[A-Za-z0-9_=.,:/@+-]{1,200}$")
_SAFE_PREFIX = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
_MAC = re.compile(r"^[0-9A-Fa-f]{2}([:-][0-9A-Fa-f]{2}){5}$")
_PCI = re.compile(r"^([0-9A-Fa-f]{4}:)?[0-9A-Fa-f]{2}:[0-9A-Fa-f]{2}\.[0-7](/\d+)?$")
_AF_PACKET = re.compile(r"^--vdev=net_af_packet\d+,iface=([A-Za-z0-9_.@:-]+)")

# kernel drivers of NICs that TRex (DPDK) supports. Others: use the Linux interface (af_packet)
DPDK_DRIVERS = frozenset(
    {
        "igb", "igc", "ixgbe", "ixgbevf", "i40e", "iavf", "ice", "e1000", "e1000e",
        "mlx5_core", "mlx4_core", "enic", "virtio-pci", "virtio_net", "vmxnet3", "ena",
        "bnxt_en", "qede", "nfp", "hns3", "atlantic", "cxgb4",
    }
)  # fmt: skip
DPDK_BOUND = frozenset({"igb_uio", "vfio-pci", "uio_pci_generic"})
# Mellanox/NVIDIA NICs stay on their kernel driver (bifurcated); TRex does not rebind them
BIFURCATED = frozenset({"mlx5_core", "mlx4_core"})


class InvalidTrexConfigError(TrexGuiError):
    code = "invalid_trex_config"


class TrexConfigMissingError(TrexGuiError):
    """TRex cannot start: no platform config on the host and none in the GUI."""

    code = "trex_config_missing"


class TrexPortInfo(BaseModel):
    """Addresses of one TRex port: IPv4 + gateway (TRex resolves the next hop with ARP), or
    fixed MAC addresses. Other keys (e.g. ``vlan``) are kept."""

    model_config = ConfigDict(extra="allow")

    ip: str | None = None
    default_gw: str | None = None
    src_mac: str | None = None
    dest_mac: str | None = None

    @field_validator("ip", "default_gw")
    @classmethod
    def _ipv4(cls, v: str | None) -> str | None:
        if v is None:
            return None
        try:
            return str(ipaddress.IPv4Address(str(v).strip()))
        except ValueError:
            raise ValueError(f"{v!r} is not an IPv4 address") from None

    @field_validator("src_mac", "dest_mac")
    @classmethod
    def _mac(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = str(v).strip()
        if not _MAC.match(v):
            raise ValueError(f"{v!r} is not a MAC address (aa:bb:cc:dd:ee:ff)")
        return v.lower().replace("-", ":")

    @model_validator(mode="after")
    def _complete(self) -> TrexPortInfo:
        if self.ip and not self.default_gw:
            raise ValueError("an IP address needs a default gateway (default_gw)")
        if self.default_gw and not self.ip:
            raise ValueError("a default gateway needs an IP address (ip)")
        return self


class TrexDualIf(BaseModel):
    """The cores of one port pair: CPU socket (NUMA node) and its data-plane threads."""

    model_config = ConfigDict(extra="allow")

    socket: int = Field(0, ge=0, le=7)
    threads: list[int] = Field(min_length=1, max_length=128)


class TrexPlatform(BaseModel):
    model_config = ConfigDict(extra="allow")

    master_thread_id: int = Field(ge=0, le=1023)
    latency_thread_id: int = Field(ge=0, le=1023)
    dual_if: list[TrexDualIf] = Field(min_length=1)


class TrexConfig(BaseModel):
    """The first (and only used) element of ``trex_cfg.yaml``."""

    model_config = ConfigDict(extra="allow")

    version: int = Field(2, description="config format; TRex needs 2")
    interfaces: list[str] = Field(
        max_length=64, description="port 0, port 1, ...: PCI, --vdev=..., dummy"
    )
    port_limit: int | None = Field(None, ge=2, le=64)
    port_info: list[TrexPortInfo] | None = None
    c: int | None = Field(None, ge=1, le=64, description="data-plane cores per port pair")
    low_end: bool | None = None
    platform: TrexPlatform | None = None
    prefix: str | None = None
    limit_memory: int | None = Field(None, ge=256, le=1048576, description="MB")
    port_bandwidth_gb: int | None = Field(None, ge=1, le=800)
    zmq_pub_port: int | None = Field(None, ge=1, le=65535)
    zmq_rpc_port: int | None = Field(None, ge=1, le=65535)
    enable_zmq_pub: bool | None = None

    @field_validator("version")
    @classmethod
    def _v2(cls, v: int) -> int:
        if v != 2:
            raise ValueError("TRex needs version 2")
        return v

    @field_validator("interfaces")
    @classmethod
    def _ifaces(cls, v: list[str]) -> list[str]:
        out = [str(x).strip() for x in v]
        for x in out:
            if not _SAFE_IFACE.match(x) or ".." in x:
                raise ValueError(
                    f"{x!r}: use a PCI address, --vdev=..., or dummy "
                    "(letters, digits and _ = . , : / @ + - only)"
                )
        if len(out) < 2:
            raise ValueError("TRex needs at least 2 ports; add 'dummy' for a port without a NIC")
        real = [x for x in out if x != "dummy"]
        if len(set(real)) != len(real):
            raise ValueError("an interface can be used only once")
        if len(out) % 2:
            raise ValueError(
                f"TRex needs an even number of ports ({len(out)} given); add 'dummy' as the last"
            )
        return out

    @field_validator("prefix")
    @classmethod
    def _prefix(cls, v: str | None) -> str | None:
        if v is None:
            return None
        if not _SAFE_PREFIX.match(v):
            raise ValueError("letters, digits, _ and - only (at most 32)")
        return v

    @field_validator("enable_zmq_pub")
    @classmethod
    def _pub(cls, v: bool | None) -> bool | None:
        if v is False:
            raise ValueError("the TRex daemon needs the ZMQ publisher; remove the key or set true")
        return v

    @model_validator(mode="after")
    def _consistent(self) -> TrexConfig:
        n = self.port_count
        if self.port_limit is not None and (
            self.port_limit > len(self.interfaces) or self.port_limit % 2
        ):
            raise ValueError(
                f"port_limit must be even and at most the number of interfaces "
                f"({len(self.interfaces)})"
            )
        if self.port_info is not None and len(self.port_info) < n:
            raise ValueError(
                f"port_info has {len(self.port_info)} entries; give one for each of the {n} ports"
            )
        if self.platform is not None:
            p = self.platform
            if p.master_thread_id == p.latency_thread_id:
                raise ValueError("platform: master and latency need different threads")
            if len(p.dual_if) < n // 2:
                raise ValueError(
                    f"platform.dual_if has {len(p.dual_if)} entries; give one for each of the "
                    f"{n // 2} port pairs"
                )
            used = {p.master_thread_id, p.latency_thread_id}
            for i, d in enumerate(p.dual_if):
                for t in d.threads:
                    if t in used:
                        raise ValueError(f"platform: thread {t} is used twice (pair {i})")
                    used.add(t)
                if self.c is not None and self.c > len(d.threads):
                    raise ValueError(
                        f"c={self.c} needs at least {self.c} threads for each port pair "
                        f"(pair {i} has {len(d.threads)})"
                    )
        return self

    @property
    def port_count(self) -> int:
        return self.port_limit or len(self.interfaces)

    def check_ports(self, rpc_port: int, pub_port: int) -> None:
        """The server entry connects to these ports; TRex must open the same."""
        rpc = self.zmq_rpc_port or DEFAULT_RPC_PORT
        pub = self.zmq_pub_port or DEFAULT_PUB_PORT
        if rpc != rpc_port or pub != pub_port:
            raise ValueError(
                f"the TRex config opens RPC port {rpc} and async port {pub}, but the server "
                f"entry uses {rpc_port} and {pub_port}; set zmq_rpc_port / zmq_pub_port the same"
            )


class TrexConfigCheck(BaseModel):
    """A checked config, the YAML file made from it and hints that do not block a start."""

    config: TrexConfig
    yaml: str
    warnings: list[str] = Field(default_factory=list)


class HostTrexConfig(BaseModel):
    """The config file on the TRex host, as its daemon reads it."""

    present: bool
    yaml: str | None = None
    config: TrexConfig | None = None  # None: missing, or the GUI cannot read it
    error: str | None = None


class NicInfo(BaseModel):
    """A network card of the TRex host, from the daemon's ``get_devices_info``."""

    pci: str
    interface: str | None = None  # Linux name while a kernel driver owns it
    driver: str | None = None
    vendor: str | None = None
    device: str | None = None
    mac: str | None = None
    numa: int | None = None
    active: bool = False  # Linux uses it now (e.g. management): TRex must not take it
    dpdk_bound: bool = False  # already bound to a DPDK driver
    dpdk_supported: bool | None = None  # by driver; None = not known


# --- conversion ------------------------------------------------------------------------------
_KEY_ORDER = (
    "version",
    "interfaces",
    "port_limit",
    "c",
    "low_end",
    "prefix",
    "limit_memory",
    "port_bandwidth_gb",
    "zmq_pub_port",
    "zmq_rpc_port",
    "enable_zmq_pub",
    "port_info",
    "platform",
)


def config_dict(cfg: TrexConfig) -> dict[str, Any]:
    """The config as TRex reads it: known keys in a fixed order, then the kept extra keys."""
    data = cfg.model_dump(mode="json", exclude_none=True)
    ordered = {k: data.pop(k) for k in _KEY_ORDER if k in data}
    ordered.update(data)
    return ordered


def render_yaml(cfg: TrexConfig, note: str | None = None) -> str:
    head = "### TRex platform config, made with TRex GUI"
    if note:
        head += f"\n### {note}"
    body = yaml.safe_dump(
        [config_dict(cfg)], sort_keys=False, default_flow_style=None, allow_unicode=True
    )
    return f"{head}\n{body}"


def _error_text(err: ValidationError) -> str:
    first = err.errors()[0]
    where = ".".join(str(x) for x in first["loc"])
    msg = str(first["msg"]).removeprefix("Value error, ")
    return f"{where}: {msg}" if where else msg


def parse_config(raw: object) -> TrexConfig:
    """A config from parsed YAML/JSON: the TRex list form (``- version: 2 ...``) or a mapping."""
    if isinstance(raw, list):
        if not raw:
            raise InvalidTrexConfigError("the file has an empty list; TRex needs one entry")
        raw = raw[0]
    if not isinstance(raw, dict):
        raise InvalidTrexConfigError(
            "not a TRex platform config (expected '- version: 2' with interfaces)"
        )
    try:
        return TrexConfig.model_validate(raw)
    except ValidationError as e:
        raise InvalidTrexConfigError(_error_text(e)) from None


def parse_yaml(text: str | bytes) -> TrexConfig:
    if len(text) > PARSE_LIMIT:
        raise InvalidTrexConfigError(f"the file is too large (at most {PARSE_LIMIT // 1024} KiB)")
    try:
        raw = yaml.safe_load(text)
    except yaml.YAMLError as e:
        raise InvalidTrexConfigError(f"not valid YAML: {e}") from None
    return parse_config(raw)


def interface_kind(iface: str) -> str:
    if iface == "dummy":
        return "dummy"
    if _AF_PACKET.match(iface):
        return "linux"
    if _PCI.match(iface):
        return "pci"
    return "custom"


def warnings_for(cfg: TrexConfig) -> list[str]:
    """Hints that do not stop TRex from starting."""
    out: list[str] = []
    kinds = [interface_kind(x) for x in cfg.interfaces]
    if cfg.port_info is None:
        out.append(
            "No addresses (port_info): TRex sends with its default MAC addresses. Set IP and "
            "gateway when a router is the device under test."
        )
    if "linux" in kinds and (cfg.c or 1) > 1:
        out.append("Linux interfaces (af_packet) have one queue: more than 1 core gives no gain.")
    if "linux" in kinds:
        out.append(
            "Linux interfaces (af_packet) go through the kernel: expect much lower rates than "
            "with DPDK."
        )
    if cfg.low_end and cfg.platform is not None:
        out.append("low_end is on: TRex ignores the platform section.")
    if all(k == "dummy" for k in kinds):
        out.append("All ports are dummy: TRex starts, but no traffic leaves the host.")
    return out


def check(cfg: TrexConfig) -> TrexConfigCheck:
    return TrexConfigCheck(config=cfg, yaml=render_yaml(cfg), warnings=warnings_for(cfg))


def nic_from_device(slot: str, d: dict[str, Any]) -> NicInfo:
    """One entry of ``dpdk_nic_bind.py -s --json`` (what ``get_devices_info`` returns)."""
    driver = d.get("Driver_str") or None
    numa = d.get("NUMA", d.get("NUMANode"))
    try:
        numa = int(numa) if numa not in (None, "", "-1") else None
    except (TypeError, ValueError):
        numa = None
    if numa is not None and numa < 0:
        numa = None
    bound = driver in DPDK_BOUND
    return NicInfo(
        pci=str(d.get("Slot") or slot),
        interface=d.get("Interface") or None,
        driver=driver,
        vendor=d.get("Vendor_str") or None,
        device=d.get("Device_str") or None,
        mac=d.get("MAC") or None,
        numa=numa,
        active=bool(d.get("Active")),
        dpdk_bound=bound,
        dpdk_supported=True if bound or driver in DPDK_DRIVERS else None,
    )


def nics_from_devices(raw: object) -> list[NicInfo]:
    if not isinstance(raw, dict):
        return []
    nics = [nic_from_device(k, v) for k, v in raw.items() if isinstance(v, dict)]
    return sorted(nics, key=lambda n: n.pci)
