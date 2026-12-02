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
