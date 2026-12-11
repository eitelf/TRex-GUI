"""Test reports through the API (#31): record, pull a (simulated) cable, stop, get the PDF."""

from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

from trex_gui.adapter import FakeTrexAdapter
from trex_gui.service.api import BridgeSettings, create_app


@pytest.fixture
def env(tmp_path):
    clock = [time.time()]
    app = create_app(
        lambda: FakeTrexAdapter(port_count=2, clock=lambda: clock[0]),
        # the background poller stays asleep: the test drives the sampling
        BridgeSettings(stats_interval=3600, reports_dir=tmp_path / "reports", report_settle=0),
    )
    with TestClient(app) as c:
        sid = c.post("/api/servers", json={"name": "Lab A", "host": "10.0.0.1"}).json()["id"]
        assert c.post(f"/api/servers/{sid}/connect").status_code == 200
        c.post(f"/api/servers/{sid}/ports/acquire", json={"ports": [0, 1]})
        c.put(f"/api/servers/{sid}/ports/1/settings", json={"name": "to DUT"})
        yield c, app, sid, clock


def tick(c, app, clock, seconds=1.0):
    clock[0] += seconds
    c.portal.call(app.state.poll_once)


def test_record_cable_pull_and_get_the_pdf(env, tmp_path):
    c, app, sid, clock = env
    r = c.post(f"/api/servers/{sid}/recording", json={"title": "Pull cable A", "note": "port 1"})
    assert r.status_code == 201, r.text
    assert c.get("/api/servers").json()[0]["recording"]["title"] == "Pull cable A"
    assert c.post(f"/api/servers/{sid}/recording", json={}).status_code == 409  # one at a time

    c.post(
        f"/api/servers/{sid}/traffic/profile",
        json={"path": "/p/udp.py", "ports": [0], "directions": {"0": 0}},
    )
    c.post(f"/api/servers/{sid}/traffic/start", json={"ports": [0], "mult": "1000pps"})
    tick(c, app, clock)  # first sample
    adapter = app.state.sessions.get(sid).adapter
    adapter.simulate_link_down(1, after=2.5, duration=2.35)
    for _ in range(9):
        tick(c, app, clock)
    c.post(f"/api/servers/{sid}/traffic/stop", json={"ports": [0]})
    tick(c, app, clock)

    r = c.post(f"/api/servers/{sid}/recording/stop")
    assert r.status_code == 200, r.text
    info = r.json()
    assert info["title"] == "Pull cable A" and info["outages"] == 1
    assert info["total_lost"] == pytest.approx(2350, abs=2)
    assert info["longest_convergence_ms"] == pytest.approx(2350, abs=5)
    assert c.get("/api/servers").json()[0]["recording"] is None

    rid = info["id"]
    assert [x["id"] for x in c.get("/api/reports").json()] == [rid]
    pdf = c.get(f"/api/reports/{rid}/pdf")
    assert pdf.status_code == 200 and pdf.content[:5] == b"%PDF-"
    assert pdf.headers["content-type"] == "application/pdf"
    assert 'filename="Pull_cable_A_' in pdf.headers["content-disposition"]
    assert (tmp_path / "reports" / f"{rid}.pdf").is_file()  # kept on the GUI server
    events = [e["message"] for e in c.get("/api/events").json()]
    assert "Link Down on port 1" in events and "Test report ready: Pull cable A" in events

    # the recording keeps what happened, e.g. the traffic actions
    rec = app.state.reports.recording(rid)
    assert [a.text for a in rec.actions] == [
        "Loaded profile udp.py",
        "Started traffic",
        "Stopped traffic",
    ]
    assert rec.setup.port_names == {1: "to DUT"}
    assert any(e.message == "Link Down on port 1" for e in rec.events)

    assert c.delete(f"/api/reports/{rid}").status_code == 204
    assert c.get("/api/reports").json() == []
    assert c.get(f"/api/reports/{rid}/pdf").status_code == 404


def test_recording_needs_a_connection_and_stops_on_disconnect(env):
    c, app, sid, clock = env
    assert c.post(f"/api/servers/{sid}/recording/stop").status_code == 409  # nothing running
    c.post(f"/api/servers/{sid}/recording", json={"title": "t"})
    tick(c, app, clock)
    c.post(f"/api/servers/{sid}/disconnect")  # ends the recording with a report
    (info,) = c.get("/api/reports").json()
    assert info["title"] == "t"
    assert c.post(f"/api/servers/{sid}/recording", json={}).status_code == 409  # not connected


def test_report_ids_are_checked(env):
    c, *_ = env
    assert c.get("/api/reports/..%2Fsecret/pdf").status_code == 404
    assert c.get("/api/reports/nope").status_code == 404


def _states(c, sid):
    return {p["port_id"]: p["state"] for p in c.get(f"/api/servers/{sid}/ports").json()}


def test_recording_starts_loaded_traffic_and_stops_it(env):
    """#33: start what is loaded but not running (last rate), stop it when the recording ends."""
    c, app, sid, clock = env
    c.post(f"/api/servers/{sid}/traffic/profile", json={"path": "/p/udp.py", "ports": [0]})
    c.post(f"/api/servers/{sid}/traffic/start", json={"ports": [0], "mult": "2000pps"})
    c.post(f"/api/servers/{sid}/traffic/stop", json={"ports": [0]})
    assert _states(c, sid)[0] == "streams"  # loaded, not running

    r = c.post(f"/api/servers/{sid}/recording", json={"title": "auto"})
    assert r.status_code == 201
    assert _states(c, sid)[0] == "transmitting"
    tick(c, app, clock)
    tick(c, app, clock)
    info = c.post(f"/api/servers/{sid}/recording/stop").json()
    assert _states(c, sid)[0] == "streams"  # stopped with the recording

    rec = app.state.reports.recording(info["id"])
    acts = [(a.text, a.details) for a in rec.actions]
    assert acts[0] == ("Started traffic (recording)", {"ports": [0], "mult": "2000pps"})
    assert acts[-1] == ("Stopped traffic (recording ended)", {"ports": [0]})
    d = next(x for x in app.state.reports.list())
    assert d.total_lost == 0
    msgs = [e["message"] for e in c.get("/api/events").json()]
    assert "Recording started traffic on ports [0]" in msgs
    assert "Recording stopped traffic on ports [0]" in msgs


def test_a_new_profile_forgets_the_last_rate(env):
    """#33: the rate remembered for a port belongs to its profile (live: a 1 pps rate from
    an earlier profile was refused by a profile with a 500 pps minimum)."""
    c, app, sid, clock = env
    c.post(f"/api/servers/{sid}/traffic/profile", json={"path": "/p/a.py", "ports": [0]})
    c.post(f"/api/servers/{sid}/traffic/start", json={"ports": [0], "mult": "2000pps"})
    c.post(f"/api/servers/{sid}/traffic/update", json={"ports": [0], "mult": "3000pps"})
    c.post(f"/api/servers/{sid}/traffic/stop", json={"ports": [0]})
    c.post(f"/api/servers/{sid}/recording", json={"title": "same profile"})
    info = c.post(f"/api/servers/{sid}/recording/stop").json()
    first = app.state.reports.recording(info["id"]).actions[0]
    assert first.details["mult"] == "3000pps"  # the rate the user ended at

    c.post(f"/api/servers/{sid}/traffic/profile", json={"path": "/p/b.py", "ports": [0]})
    c.post(f"/api/servers/{sid}/recording", json={"title": "new profile"})
    info = c.post(f"/api/servers/{sid}/recording/stop").json()
    first = app.state.reports.recording(info["id"]).actions[0]
    assert (first.text, first.details["mult"]) == ("Started traffic (recording)", "1")


def test_recording_can_leave_traffic_alone(env):
    c, app, sid, clock = env
    c.post(f"/api/servers/{sid}/traffic/profile", json={"path": "/p/udp.py", "ports": [0]})
    c.post(f"/api/servers/{sid}/recording", json={"title": "manual", "traffic": False})
    assert _states(c, sid)[0] == "streams"  # not started
    c.post(f"/api/servers/{sid}/traffic/start", json={"ports": [0], "mult": "1"})
    c.post(f"/api/servers/{sid}/recording/stop")
    assert _states(c, sid)[0] == "transmitting"  # still running: the user owns it
    c.post(f"/api/servers/{sid}/traffic/stop", json={"ports": [0]})


def test_recording_with_nothing_loaded_says_so(env):
    c, app, sid, clock = env
    c.post(f"/api/servers/{sid}/recording", json={"title": "empty"})
    msgs = [e["message"] for e in c.get("/api/events").json()]
    assert "Recording: no loaded traffic to start (or already running)" in msgs
    c.post(f"/api/servers/{sid}/recording/stop")


def test_recording_starts_and_stops_a_loaded_astf_profile(tmp_path):
    from trex_gui.adapter import FakeAstfAdapter

    app = create_app(
        lambda: FakeTrexAdapter(port_count=2),
        BridgeSettings(stats_interval=3600, reports_dir=tmp_path, report_settle=0),
        {"ASTF": lambda: FakeAstfAdapter(port_count=2)},
    )
    with TestClient(app) as c:
        sid = c.post("/api/servers", json={"name": "A", "host": "lab-astf"}).json()["id"]
        assert c.post(f"/api/servers/{sid}/connect").json()["mode"] == "ASTF"
        c.post(f"/api/servers/{sid}/ports/acquire", json={"ports": [0, 1]})
        c.post(f"/api/servers/{sid}/traffic/profile", json={"path": "/p/http.py", "ports": [0, 1]})
        c.post(f"/api/servers/{sid}/astf/start", json={"mult": 7, "latency_pps": 50})
        c.post(f"/api/servers/{sid}/traffic/stop", json={"ports": [0, 1]})
        c.post(f"/api/servers/{sid}/recording", json={"title": "astf"})
        st = c.get(f"/api/servers/{sid}/astf/stats").json()
        assert st["profile_state"] == "transmitting" and st["cps"] == 700  # last mult 7
        info = c.post(f"/api/servers/{sid}/recording/stop").json()
        assert c.get(f"/api/servers/{sid}/astf/stats").json()["profile_state"] == "loaded"
        rec = app.state.reports.recording(info["id"])
        assert rec.actions[0].text == "Started ASTF traffic (recording)"
        assert rec.actions[0].details == {"mult": 7.0, "latency_pps": 50}


def test_events_before_the_start_stay_out_of_the_report(env):
    """#38: TRex events waiting to be fetched when the recording starts belong to the log,
    not to the report (they used to be stamped at fetch time and land inside)."""
    c, app, sid, clock = env
    clock[0] = time.time() + 5  # the fake dates it "now"; fetched only after the start
    adapter = app.state.sessions.get(sid).adapter
    adapter._emit("Port 0 was taken by you")
    c.post(f"/api/servers/{sid}/recording", json={"title": "window", "traffic": False})
    tick(c, app, clock)
    info = c.post(f"/api/servers/{sid}/recording/stop").json()
    rec = app.state.reports.recording(info["id"])
    assert all("taken" not in e.message for e in rec.events)
    log = [e["message"] for e in c.get("/api/events").json()]
    assert "Port 0 was taken by you" in log  # still in the event log


def test_report_lists_only_events_inside_the_window():
    from test_report_analysis import outage_recording

    from trex_gui.adapter.models import Event
    from trex_gui.reports.pdf import events_in_window

    rec = outage_recording(0)
    t0, t1 = rec.started_at, rec.samples[-1].t
    rec.events = [
        Event(timestamp=t, message=m)
        for t, m in ((t0 - 1, "before"), (t0 + 1, "inside"), (t1 + 1, "after"))
    ]
    assert [e.message for e in events_in_window(rec, t0, t1)] == ["inside"]


def test_trex_event_time():
    from trex_gui.adapter.stl import event_time

    sec = time.mktime(time.strptime("2026-12-06 10:00:05", "%Y-%m-%d %H:%M:%S"))
    # fetched within its second: the fetch time
    assert event_time("2026-12-06 10:00:05", sec + 0.3) == sec + 0.3
    # fetched later: the end of its second, not the fetch time
    assert event_time("2026-12-06 10:00:05", sec + 40) == pytest.approx(sec + 0.999)
    assert event_time("garbage", 123.0) == 123.0
    assert event_time("2026-12-06 10:00:05", sec - 10) == sec - 10  # never in the future


def test_a_start_during_a_recording_keeps_the_counters(env):
    """#43: the start clears the counters, but not while a recording runs (its report compares
    the first and the last pg_id/ASTF sample)."""
    c, app, sid, clock = env
    base = f"/api/servers/{sid}"
    c.post(f"{base}/traffic/profile", json={"path": "/p/udp.py", "ports": [0]})
    c.post(f"{base}/traffic/start", json={"ports": [0], "mult": "1kpps"})
    clock[0] += 5
    c.post(f"{base}/traffic/stop", json={"ports": [0]})
    sent = c.get(f"{base}/stats").json()["ports"]["0"]["opackets"]
    assert sent >= 5000
    c.post(f"{base}/recording", json={"title": "keep", "traffic": False})
    c.post(f"{base}/traffic/start", json={"ports": [0], "mult": "1kpps"})
    assert c.get(f"{base}/stats").json()["ports"]["0"]["opackets"] >= sent
    msgs = [e["message"] for e in c.get("/api/events").json()]
    assert "Counters not cleared at start: a recording is running" in msgs
    c.post(f"{base}/recording/stop")
    c.post(f"{base}/traffic/stop", json={"ports": [0]})
    c.post(f"{base}/traffic/start", json={"ports": [0], "mult": "1kpps"})
    assert c.get(f"{base}/stats").json()["ports"]["0"]["opackets"] < sent  # cleared again
