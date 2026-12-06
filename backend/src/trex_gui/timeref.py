"""Time reference (#39, D-033): how far the GUI server's clock is from a reference clock.

Every timestamp in the logs and test reports comes from the GUI server's clock. To match
them with logs of switches and DUTs, the GUI measures that clock against a reference:

- **NTP:** an SNTP query (RFC 4330) to the server you enter; best of a few samples. Gives
  the offset (reference - GUI clock), its uncertainty (half the round trip), stratum and
  reference id. Times shown in reports and logs are corrected by the offset.
- **PTP:** the GUI host keeps its clock in PTP time with linuxptp (ptp4l, phc2sys). The GUI
  reads ptp4l's state through its local management socket (the read-only one by default,
  ``/var/run/ptp4lro``): TIME_STATUS_NP (offset to the master, grandmaster) and
  PORT_DATA_SET (port state). The system clock is taken as PTP time, so no correction is
  applied; the offset to the master is reported as the sync quality.

Only the standard library: a UDP socket for NTP, a Unix datagram socket for ptp4l.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import re
import socket
import struct
import tempfile
import threading
import time
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, field_validator

log = logging.getLogger("trex_gui.timeref")

Source = Literal["none", "ntp", "ptp"]
_HOST = re.compile(r"^[A-Za-z0-9.:\[\]_-]{1,253}$")
_PATH = re.compile(r"^/[A-Za-z0-9._/-]{1,200}$")


class TimeRefSettings(BaseModel):
    source: Source = "none"
    ntp_server: str | None = Field(
        None, max_length=260, description="NTP server: host, host:port or [IPv6]:port"
    )
    ptp_socket: str = Field(
        "/var/run/ptp4lro",
        max_length=200,
        description="ptp4l management socket (uds_ro_address; /var/run/ptp4l needs root)",
    )
    ptp_domain: int = Field(0, ge=0, le=255, description="PTP domain of ptp4l")

    @field_validator("ntp_server")
    @classmethod
    def _host(cls, v: str | None) -> str | None:
        v = (v or "").strip()
        if not v:
            return None
        if not _HOST.match(v):
            raise ValueError("a host name or address, optionally with :port")
        return v

    @field_validator("ptp_socket")
    @classmethod
    def _path(cls, v: str) -> str:
        v = v.strip()
        if not _PATH.match(v) or ".." in v:
            raise ValueError("an absolute socket path, e.g. /var/run/ptp4lro")
        return v


class TimeRefStatus(BaseModel):
    """One measurement. ``offset_ms`` is reference minus GUI clock: add it to a GUI time to
    get the reference time (0 for PTP, whose clock the system follows)."""

    source: Source
    ok: bool
    checked_at: float
    reference: str | None = None  # "ntp.lab (stratum 2, ref GPS)", "PTP grandmaster …"
    offset_ms: float = 0.0
    uncertainty_ms: float | None = None  # NTP: half the round trip
    stratum: int | None = None  # NTP
    ptp_master_offset_ns: int | None = None  # ptp4l's offset to the master
    ptp_port_state: str | None = None  # e.g. SLAVE
    ptp_grandmaster: str | None = None
    message: str | None = None


# --- NTP (SNTP client, RFC 4330) ---------------------------------------------------------
NTP_EPOCH = 2208988800  # 1900-01-01 -> 1970-01-01


def _ntp_ts(b: bytes) -> float:
    sec, frac = struct.unpack("!II", b)
    return sec - NTP_EPOCH + frac / 2**32


def _to_ntp(t: float) -> bytes:
    sec = int(t) + NTP_EPOCH
    return struct.pack("!II", sec & 0xFFFFFFFF, int((t % 1) * 2**32) & 0xFFFFFFFF)


def split_host(server: str, default_port: int) -> tuple[str, int]:
    """'host', 'host:123', '[::1]:123', '::1' -> (host, port)."""
    if server.startswith("["):
        host, _, rest = server[1:].partition("]")
        return host, int(rest[1:]) if rest.startswith(":") and rest[1:] else default_port
    if server.count(":") == 1:
        host, port = server.split(":")
        return host, int(port)
    return server, default_port


def ntp_query(server: str, timeout: float = 2.0, samples: int = 4) -> TimeRefStatus:
    host, port = split_host(server, 123)
    best: tuple[float, float, int, str] | None = None  # delay, offset, stratum, refid
    error = None
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_DGRAM)
    except OSError as e:
        return _fail("ntp", f"NTP server {server}: {e}")
    family, _, _, _, addr = infos[0]
    with socket.socket(family, socket.SOCK_DGRAM) as sock:
        sock.settimeout(timeout)
        for _ in range(samples):
            t1 = time.time()
            req = bytearray(48)
            req[0] = (0 << 6) | (4 << 3) | 3  # LI 0, version 4, mode 3 (client)
            req[40:48] = _to_ntp(t1)  # transmit timestamp, echoed as "originate"
            try:
                sock.sendto(bytes(req), addr)
                data, _ = sock.recvfrom(512)
            except OSError as e:
                error = f"NTP server {server}: {e or 'no answer'}"
                continue
            t4 = time.time()
            if len(data) < 48 or (data[0] & 0x07) not in (4, 5):
                error = f"NTP server {server}: not an NTP answer"
                continue
            stratum = data[1]
            if stratum == 0 or (data[0] >> 6) == 3:
                error = f"NTP server {server} is not synchronized (kiss-o'-death or LI=3)"
                continue
            t2, t3 = _ntp_ts(data[32:40]), _ntp_ts(data[40:48])
            delay = (t4 - t1) - (t3 - t2)
            offset = ((t2 - t1) + (t3 - t4)) / 2
            refid = (
                data[12:16].decode("ascii", "replace").strip("\x00 ")
                if stratum == 1
                else ".".join(str(b) for b in data[12:16])
            )
            if best is None or delay < best[0]:
                best = (max(delay, 0.0), offset, stratum, refid)
    if best is None:
        return _fail("ntp", error or f"NTP server {server}: no answer")
    delay, offset, stratum, refid = best
    return TimeRefStatus(
        source="ntp",
        ok=True,
        checked_at=time.time(),
        reference=f"NTP {server} (stratum {stratum}, ref {refid})",
        offset_ms=offset * 1000,
        uncertainty_ms=delay * 1000 / 2,
        stratum=stratum,
    )


# --- PTP (linuxptp management over its Unix socket) ---------------------------------------
TIME_STATUS_NP = 0xC000
PORT_DATA_SET = 0x2004
_TLV_MANAGEMENT, _TLV_ERROR = 0x0001, 0x0002
PORT_STATES = {
    1: "INITIALIZING",
    2: "FAULTY",
    3: "DISABLED",
    4: "LISTENING",
    5: "PRE_MASTER",
    6: "MASTER",
    7: "PASSIVE",
    8: "UNCALIBRATED",
    9: "SLAVE",
}


def ptp_get_request(management_id: int, sequence: int, domain: int = 0) -> bytes:
    """A GET management message (IEEE 1588-2008 §15), as linuxptp's pmc sends it with -z."""
    tlv = struct.pack("!HHH", _TLV_MANAGEMENT, 2, management_id)
    body = b"\xff" * 10 + bytes([0, 0, 0, 0])  # any port, hops 0/0, action GET, reserved
    length = 34 + len(body) + len(tlv)
    header = struct.pack(
        "!BBHBBH8s4s8sHHBb",
        0x0D,  # management message
        0x02,  # PTP version 2
        length,
        domain,
        0,
        0,  # flags
        b"\x00" * 8,  # correction
        b"\x00" * 4,
        os.getpid().to_bytes(8, "big"),  # our clock identity (any)
        0,  # port number
        sequence & 0xFFFF,
        0x04,  # control: management
        0x7F,
    )
    return header + body + tlv


def ptp_parse(data: bytes) -> tuple[int, bytes]:
    """(management id, data field) of a management response; raises ValueError on error."""
    if len(data) < 54 or data[0] & 0x0F != 0x0D:
        raise ValueError("not a PTP management message")
    tlv_type, tlv_len, mid = struct.unpack("!HHH", data[48:54])
    if tlv_type == _TLV_ERROR:
        raise ValueError(f"ptp4l refused the request (management error, id 0x{mid:04x})")
    if tlv_type != _TLV_MANAGEMENT:
        raise ValueError(f"unexpected TLV type {tlv_type}")
    return mid, data[54 : 54 + tlv_len - 2]


def _clock_id(b: bytes) -> str:
    h = b.hex()
    return f"{h[0:6]}.{h[6:10]}.{h[10:16]}"


def parse_time_status(field: bytes) -> tuple[int, bool, str]:
    """master_offset (ns), gmPresent, gmIdentity from TIME_STATUS_NP."""
    master_offset = struct.unpack("!q", field[0:8])[0]
    gm_present = struct.unpack("!i", field[38:42])[0] != 0
    return master_offset, gm_present, _clock_id(field[42:50])


def ptp_query(settings: TimeRefSettings, timeout: float = 1.0) -> TimeRefStatus:
    if not hasattr(socket, "AF_UNIX"):
        return _fail("ptp", "PTP needs Linux (linuxptp's Unix socket)")
    tmp = tempfile.mkdtemp(prefix="trex-gui-pmc-")
    me = os.path.join(tmp, "pmc")
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)  # type: ignore[attr-defined]
    try:
        sock.bind(me)
        sock.settimeout(timeout)
        try:
            sock.sendto(
                ptp_get_request(TIME_STATUS_NP, 1, settings.ptp_domain), settings.ptp_socket
            )
            sock.sendto(ptp_get_request(PORT_DATA_SET, 2, settings.ptp_domain), settings.ptp_socket)
        except OSError as e:
            return _fail("ptp", f"ptp4l not reachable at {settings.ptp_socket}: {e}")
        status: tuple[int, bool, str] | None = None
        states: list[str] = []
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline and (status is None or not states):
            try:
                data = sock.recv(1024)
            except OSError:
                break
            try:
                mid, field = ptp_parse(data)
            except ValueError as e:
                return _fail("ptp", str(e))
            if mid == TIME_STATUS_NP:
                status = parse_time_status(field)
            elif mid == PORT_DATA_SET and len(field) > 10:
                states.append(PORT_STATES.get(field[10], str(field[10])))
        if status is None:
            return _fail(
                "ptp",
                f"no answer from ptp4l at {settings.ptp_socket} (domain {settings.ptp_domain})",
            )
        offset_ns, gm_present, gm = status
        state = "SLAVE" if "SLAVE" in states else (states[0] if states else None)
        own_gm = not gm_present and state == "MASTER"  # this host is the grandmaster
        ok = (gm_present and state in ("SLAVE", None)) or own_gm
        if own_gm:
            message = "this host is the PTP grandmaster: the other devices follow its clock"
        elif not gm_present:
            message = "ptp4l has no grandmaster"
        elif not ok:
            message = f"ptp4l port state {state}: the clock is not (yet) following the master"
        else:
            message = None
        return TimeRefStatus(
            source="ptp",
            ok=ok,
            checked_at=time.time(),
            reference=f"PTP grandmaster {gm} (domain {settings.ptp_domain})",
            offset_ms=0.0,
            uncertainty_ms=abs(offset_ns) / 1e6,
            ptp_master_offset_ns=offset_ns,
            ptp_port_state=state,
            ptp_grandmaster=gm,
            message=message,
        )
    finally:
        sock.close()
        with contextlib.suppress(OSError):
            os.unlink(me)
        with contextlib.suppress(OSError):
            os.rmdir(tmp)


def _fail(source: Source, message: str) -> TimeRefStatus:
    return TimeRefStatus(source=source, ok=False, checked_at=time.time(), message=message)


def measure(settings: TimeRefSettings) -> TimeRefStatus | None:
    if settings.source == "ntp":
        if not settings.ntp_server:
            return _fail("ntp", "no NTP server set")
        return ntp_query(settings.ntp_server)
    if settings.source == "ptp":
        return ptp_query(settings)
    return None


class TimeRef:
    """The GUI-wide setting (``timeref.json`` in the data directory) and the last result."""

    def __init__(self, path: Path | None) -> None:
        self.path = path
        self._lock = threading.Lock()
        self.settings = TimeRefSettings()
        self.status: TimeRefStatus | None = None
        if path is not None and path.is_file():
            try:
                self.settings = TimeRefSettings.model_validate_json(path.read_text("utf-8"))
            except (OSError, ValueError) as e:
                log.error("cannot read %s (%s); time reference off", path, e)

    def save(self, settings: TimeRefSettings) -> None:
        with self._lock:
            self.settings = settings
            self.status = None
            if self.path is None:
                return
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(settings.model_dump(), indent=2), encoding="utf-8")
            os.replace(tmp, self.path)

    def check(self) -> TimeRefStatus | None:
        """Measure now (blocking: a few network round trips). Run in a thread."""
        st = measure(self.settings)
        with self._lock:
            self.status = st
        return st
