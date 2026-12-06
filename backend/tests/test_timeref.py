"""Time reference: NTP offset, PTP via ptp4l's management socket, API, report (#39)."""

from __future__ import annotations

import os
import socket
import struct
import sys
import tempfile
import threading
import time

import pytest
from fastapi.testclient import TestClient

from trex_gui.adapter import FakeTrexAdapter
from trex_gui.timeref import (
    PORT_DATA_SET,
    TIME_STATUS_NP,
    TimeRefSettings,
    TimeRefStatus,
    _to_ntp,
    ntp_query,
    parse_time_status,
    ptp_get_request,
    ptp_parse,
    ptp_query,
    split_host,
)


# --- NTP ------------------------------------------------------------------------------------
class FakeNtp:
    """An NTP server whose clock runs ``skew`` seconds ahead of ours."""

    def __init__(self, skew: float, stratum: int = 2) -> None:
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.port = self.sock.getsockname()[1]
        self.skew, self.stratum = skew, stratum
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self) -> None:
        while True:
            try:
                data, addr = self.sock.recvfrom(512)
            except OSError:
                return
            t2 = time.time() + self.skew
            r = bytearray(48)
            r[0] = (0 << 6) | (4 << 3) | 4  # server
            r[1] = self.stratum
            r[12:16] = bytes([10, 0, 0, 1])
            r[24:32] = data[40:48]
            r[32:40] = _to_ntp(t2)
            r[40:48] = _to_ntp(time.time() + self.skew)
            self.sock.sendto(bytes(r), addr)

    def close(self) -> None:
        self.sock.close()


def test_ntp_offset_against_a_server_5_s_ahead():
    srv = FakeNtp(5.0)
    try:
        st = ntp_query(f"127.0.0.1:{srv.port}")
    finally:
        srv.close()
    assert st.ok and st.source == "ntp"
    assert st.offset_ms == pytest.approx(5000, abs=20)
    assert st.uncertainty_ms is not None and st.uncertainty_ms < 20
    assert st.stratum == 2
    assert st.reference == f"NTP 127.0.0.1:{srv.port} (stratum 2, ref 10.0.0.1)"


def test_ntp_unsynchronized_server_and_no_answer():
    srv = FakeNtp(0, stratum=0)
    try:
        st = ntp_query(f"127.0.0.1:{srv.port}", timeout=0.5, samples=1)
    finally:
        srv.close()
    assert not st.ok and "not synchronized" in (st.message or "")
    quiet = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    quiet.bind(("127.0.0.1", 0))
    try:
        st = ntp_query(f"127.0.0.1:{quiet.getsockname()[1]}", timeout=0.2, samples=1)
    finally:
        quiet.close()
    assert not st.ok and st.message


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("ntp.lab", ("ntp.lab", 123)),
        ("ntp.lab:1123", ("ntp.lab", 1123)),
        ("[2001:db8::1]:124", ("2001:db8::1", 124)),
        ("[2001:db8::1]", ("2001:db8::1", 123)),
        ("2001:db8::1", ("2001:db8::1", 123)),
    ],
)
def test_split_host(text, expected):
    assert split_host(text, 123) == expected


@pytest.mark.parametrize("bad", ["ntp lab", "a;b", "$(x)"])
def test_settings_reject_odd_hosts_and_paths(bad):
    with pytest.raises(ValueError):
        TimeRefSettings(source="ntp", ntp_server=bad)
    with pytest.raises(ValueError):
        TimeRefSettings(source="ptp", ptp_socket="relative/" + bad)
    with pytest.raises(ValueError):
        TimeRefSettings(source="ptp", ptp_socket="/var/run/../etc/x")


# --- PTP ------------------------------------------------------------------------------------
GM = bytes.fromhex("ea2819fffeb73883")


def time_status_field(offset_ns: int, gm_present: bool) -> bytes:
    return (
        struct.pack("!qqiiH", offset_ns, 0, 0, 0, 0)
        + b"\x00" * 12
        + struct.pack("!i", 1 if gm_present else 0)
        + GM
    )


def response(request: bytes, mid: int, field: bytes, tlv_type: int = 1) -> bytes:
    """ptp4l's answer: the request header/body with a RESPONSE TLV."""
    tlv = struct.pack("!HHH", tlv_type, 2 + len(field), mid) + field
    head = bytearray(request[:48])
    head[2:4] = struct.pack("!H", 48 + len(tlv))
    head[46] = 2  # action RESPONSE
    return bytes(head) + tlv


def port_data_field(state: int) -> bytes:
    return b"\x00" * 10 + bytes([state]) + b"\x00" * 15


def test_ptp_request_is_a_get_management_message():
    req = ptp_get_request(TIME_STATUS_NP, 7, domain=3)
    assert len(req) == 54 and req[0] == 0x0D and req[1] == 2 and req[4] == 3
    assert struct.unpack("!H", req[2:4])[0] == 54
    assert struct.unpack("!H", req[30:32])[0] == 7  # sequence id
    assert req[32] == 0x04 and req[34:44] == b"\xff" * 10 and req[46] == 0  # GET
    assert struct.unpack("!HHH", req[48:54]) == (1, 2, TIME_STATUS_NP)


def test_ptp_parse_time_status_and_errors():
    req = ptp_get_request(TIME_STATUS_NP, 1)
    mid, field = ptp_parse(response(req, TIME_STATUS_NP, time_status_field(-450, True)))
    assert mid == TIME_STATUS_NP
    assert parse_time_status(field) == (-450, True, "ea2819.fffe.b73883")
    with pytest.raises(ValueError, match="refused"):
        ptp_parse(response(req, TIME_STATUS_NP, b"", tlv_type=2))
    with pytest.raises(ValueError):
        ptp_parse(b"\x00" * 60)


@pytest.mark.skipif(sys.platform == "win32", reason="Unix datagram sockets (linuxptp)")
@pytest.mark.parametrize(
    ("state", "gm_present", "ok", "message"),
    [
        (9, True, True, None),  # SLAVE following a grandmaster
        (6, False, True, "this host is the PTP grandmaster"),
        (8, True, False, "UNCALIBRATED"),
        (4, False, False, "no grandmaster"),
    ],
)
def test_ptp_query_against_a_fake_ptp4l(state, gm_present, ok, message):
    path = os.path.join(tempfile.mkdtemp(), "ptp4lro")
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
    srv.bind(path)

    def serve() -> None:
        for _ in range(2):
            req, addr = srv.recvfrom(1024)
            mid = struct.unpack("!H", req[52:54])[0]
            field = (
                time_status_field(-450, gm_present)
                if mid == TIME_STATUS_NP
                else port_data_field(state)
            )
            assert mid in (TIME_STATUS_NP, PORT_DATA_SET)
            srv.sendto(response(req, mid, field), addr)

    threading.Thread(target=serve, daemon=True).start()
    try:
        st = ptp_query(TimeRefSettings(source="ptp", ptp_socket=path))
    finally:
        srv.close()
    assert st.ok is ok
    assert st.ptp_master_offset_ns == -450 and st.ptp_grandmaster == "ea2819.fffe.b73883"
    assert st.offset_ms == 0.0  # the system clock is PTP time
    if message:
        assert message in (st.message or "")
    else:
        assert st.message is None and st.ptp_port_state == "SLAVE"


def test_ptp_socket_missing():
    st = ptp_query(TimeRefSettings(source="ptp", ptp_socket="/nonexistent/ptp4lro"))
    assert not st.ok and st.message


# --- API and report ---------------------------------------------------------------------------
def test_api_set_check_and_persist(tmp_path):
    from trex_gui.service.api import BridgeSettings, create_app

    srv = FakeNtp(0.25)
    file = tmp_path / "timeref.json"
    settings = BridgeSettings(stats_interval=3600, timeref_file=file)
    try:
        with TestClient(create_app(FakeTrexAdapter, settings)) as c:
            assert c.get("/api/timeref").json() == {
                "settings": {
                    "source": "none",
                    "ntp_server": None,
                    "ptp_socket": "/var/run/ptp4lro",
                    "ptp_domain": 0,
                },
                "status": None,
            }
            r = c.put("/api/timeref", json={"source": "ntp", "ntp_server": f"127.0.0.1:{srv.port}"})
            assert r.status_code == 200, r.text
            st = r.json()["status"]
            assert st["ok"] and st["offset_ms"] == pytest.approx(250, abs=20)
            assert c.post("/api/timeref/check").json()["status"]["ok"]
            msgs = [e["message"] for e in c.get("/api/events").json()]
            assert any(m.startswith("Time reference: NTP 127.0.0.1") for m in msgs)
            bad = c.put("/api/timeref", json={"source": "ntp", "ntp_server": "a b"})
            assert bad.status_code == 422
        # kept for the next start
        with TestClient(create_app(FakeTrexAdapter, settings)) as c:
            assert c.get("/api/timeref").json()["settings"]["source"] == "ntp"
    finally:
        srv.close()


def test_recording_keeps_the_measurements(tmp_path):
    from trex_gui.service.api import BridgeSettings, create_app

    srv = FakeNtp(0.1)
    app = create_app(
        lambda: FakeTrexAdapter(port_count=2),
        BridgeSettings(stats_interval=3600, report_settle=0),
    )
    try:
        with TestClient(app) as c:
            c.put("/api/timeref", json={"source": "ntp", "ntp_server": f"127.0.0.1:{srv.port}"})
            sid = c.post("/api/servers", json={"name": "A", "host": "h"}).json()["id"]
            c.post(f"/api/servers/{sid}/connect")
            c.post(f"/api/servers/{sid}/recording", json={"title": "t", "traffic": False})
            info = c.post(f"/api/servers/{sid}/recording/stop").json()
            rec = app.state.reports.recording(info["id"])
    finally:
        srv.close()
    assert len(rec.timeref) == 2  # start and end
    assert all(x.ok and x.offset_ms == pytest.approx(100, abs=20) for x in rec.timeref)


def _status(**kw) -> TimeRefStatus:
    return TimeRefStatus(checked_at=0, **{"source": "ntp", "ok": True, **kw})


def test_report_clock_reference_text():
    from test_report_analysis import outage_recording

    from trex_gui.reports.pdf import clock_reference

    rec = outage_recording(0)
    assert clock_reference(rec) == (0.0, "none set: times are the GUI server's clock")
    rec.timeref = [
        _status(offset_ms=10, uncertainty_ms=0.5, reference="NTP n (stratum 2, ref x)"),
        _status(offset_ms=12, uncertainty_ms=0.7, reference="NTP n (stratum 2, ref x)"),
        _status(ok=False, message="timed out"),
    ]
    off, txt = clock_reference(rec)
    assert off == pytest.approx(0.012)
    assert "offset +12.0 ms (±0.7 ms, drift 2.0 ms; measured 2x, 1 failed)" in txt
    rec.timeref = [_status(ok=False, message="no answer")]
    assert clock_reference(rec) == (0.0, "NTP not available (no answer): GUI server clock")
    rec.timeref = [
        _status(
            source="ptp",
            reference="PTP grandmaster g (domain 0)",
            ptp_port_state="SLAVE",
            ptp_master_offset_ns=-1200,
        )
    ]
    off, txt = clock_reference(rec)
    assert off == 0.0 and "port SLAVE, offset to master up to 1,200 ns" in txt
