"""Report analysis (#31): loss-derived convergence, outage windows, streams, resets."""

from __future__ import annotations

import pytest

from trex_gui.adapter.models import (
    FlowStats,
    GlobalStats,
    LatencyStats,
    PgidStats,
    PortInfo,
    PortStats,
    StatsSnapshot,
)
from trex_gui.reports.analysis import analyze, direction_result
from trex_gui.reports.model import Recording, Sample, Setup
from trex_gui.servers import PortGroup

T0 = 1_796_000_000.0  # realistic epoch seconds
PPS = 1000


def sample(
    t: float,
    tx0: int,
    rx1: int,
    tx1: int = 0,
    rx0: int = 0,
    link1: bool = True,
    pg: PgidStats | None = None,
) -> Sample:
    return Sample(
        t=t,
        stats=StatsSnapshot(
            timestamp=t,
            global_=GlobalStats(),
            ports={
                0: PortStats(port_id=0, opackets=tx0, ipackets=rx0, tx_pps=PPS),
                1: PortStats(port_id=1, opackets=tx1, ipackets=rx1, rx_pps=PPS),
            },
            total=PortStats(),
        ),
        ports=[PortInfo(port_id=0, link_up=True), PortInfo(port_id=1, link_up=link1)],
        pgids=pg,
    )


def outage_recording(lost: int = 2350, groups=None) -> Recording:
    """10 s of 1000 pps from port 0 to port 1; `lost` packets missing in seconds 4..7."""
    samples = []
    rx = 0
    per_second_loss = {4: 1000, 5: 1000, 6: lost - 2000} if lost > 2000 else {4: lost}
    for i in range(11):
        if i > 0:
            rx += PPS - per_second_loss.get(i - 1, 0)
        samples.append(sample(T0 + i, tx0=i * PPS, rx1=rx, link1=not (4 <= i <= 6)))
    return Recording(
        id="r1",
        server_id="s1",
        title="Pull the cable",
        started_at=T0,
        stopped_at=T0 + 10,
        setup=Setup(
            server_name="Lab A",
            host="10.0.0.1",
            sync_port=4501,
            username="me",
            port_groups=groups
            if groups is not None
            else [PortGroup(name="Ports 0↔1", src=[0], dst=[1], bidirectional=False)],
            port_names={1: "to DUT"},
        ),
        samples=samples,
    )


def test_loss_derived_convergence_and_outage_window():
    a = analyze(outage_recording(2350))
    (d,) = a.directions
    assert (d.label, d.tx_port, d.rx_port) == ("Ports 0↔1: 0 → 1", 0, 1)
    assert (d.tx_packets, d.rx_packets, d.lost_packets) == (10_000, 7_650, 2_350)
    assert d.loss_pct == pytest.approx(23.5)
    assert d.convergence_ms == pytest.approx(2350)  # ms resolution from 1 s samples
    (o,) = d.outages
    assert (o.start, o.end) == (T0 + 4, T0 + 7) and o.lost_packets == 2350
    assert o.convergence_ms == pytest.approx(2350)
    assert a.total_lost == 2350 and a.longest_convergence_ms == pytest.approx(2350)


def test_short_outage_within_one_second():
    a = analyze(outage_recording(120))  # 120 ms of loss inside one interval
    (o,) = a.directions[0].outages
    assert o.lost_packets == 120 and o.convergence_ms == pytest.approx(120)
    assert o.end - o.start == 1  # the window is only as fine as the samples


def test_small_loss_below_ratio_is_counted_but_no_outage():
    rec = outage_recording(0)
    rec.samples[5].stats.ports[1].ipackets -= 50  # 5 % missing in one interval, then back
    for s in rec.samples[6:]:
        s.stats.ports[1].ipackets -= 50
    (d,) = analyze(rec).directions
    assert d.lost_packets == 50 and d.outages == []


def test_bidirectional_groups_give_both_directions_and_link_changes():
    groups = [PortGroup(name="G", src=[0], dst=[1], bidirectional=True)]
    a = analyze(outage_recording(2000, groups))
    assert [d.label for d in a.directions] == ["G: 0 → 1", "G: 1 → 0"]
    assert a.directions[1].tx_packets == 0  # port 1 sent nothing: no loss, no outage
    p1 = next(p for p in a.ports if p.port == 1)
    assert p1.name == "to DUT"
    assert p1.link_changes == [(T0 + 4, False), (T0 + 7, True)]


def test_cleared_counters_are_skipped_not_counted_as_loss():
    rec = outage_recording(0)
    for s in rec.samples[6:]:  # "Clear counters" between sample 5 and 6
        s.stats.ports[0].opackets -= 6000
        s.stats.ports[1].ipackets -= 6000
    a = analyze(rec)
    (d,) = a.directions
    assert d.lost_packets == 0 and d.outages == []
    assert d.tx_packets == 9000  # the reset interval is left out
    assert a.counter_resets == 1  # one Clear counters


def test_pg_id_streams_exact_loss_and_latency():
    def pg(tx, rx, dropped, last_max, pps=500):
        return PgidStats(
            timestamp=0,
            flow=[FlowStats(pg_id=7, tx_pkts=tx, rx_pkts=rx, tx_pps=pps)],
            latency=[
                LatencyStats(
                    pg_id=8,
                    average=40,
                    total_min=10,
                    total_max=90,
                    jitter=5,
                    last_max=last_max,
                    dropped=dropped,
                    out_of_order=1,
                )
            ],
        )

    rec = outage_recording(0)
    rec.samples[0].pgids = pg(0, 0, 0, 50, pps=0)  # not started yet
    rec.samples[5].pgids = pg(2500, 1800, 40, 25_000)  # latency spike during the outage
    rec.samples[7].pgids = pg(4000, 3100, 41, 60)  # still sending: TX/RX not final
    rec.samples[8].pgids = pg(5000, 4170, 41, 60, pps=0)  # stopped, RX still catching up
    rec.samples[9].pgids = pg(5000, 4290, 41, 60, pps=0)
    rec.samples[-1].pgids = pg(5000, 4290, 41, 60, pps=0)  # unchanged: counters final
    (s7, s8) = analyze(rec).streams
    assert (s7.pg_id, s7.lost_packets, s7.settled) == (7, 710, True)
    assert s7.convergence_ms == pytest.approx(1420)  # 710 lost at 500 pps
    assert (s8.pg_id, s8.dropped, s8.latency_max_us) == (8, 41, 25_000)
    assert analyze(rec).max_latency_us == 25_000


def test_stream_still_sending_at_the_end_claims_no_loss():
    """TRex reads a stream's TX and RX at slightly different moments: while it sends,
    tx - rx is not loss (#31: a clean run showed 'convergence 244 ms')."""
    rec = outage_recording(0)
    rec.samples[0].pgids = PgidStats(timestamp=0, flow=[FlowStats(pg_id=7, tx_pps=0)])
    rec.samples[-1].pgids = PgidStats(
        timestamp=0, flow=[FlowStats(pg_id=7, tx_pkts=5000, rx_pkts=4878, tx_pps=500)]
    )
    a = analyze(rec)
    (s7,) = a.streams
    assert (s7.tx_packets, s7.lost_packets, s7.settled) == (5000, 0, False)
    assert s7.convergence_ms is None and a.longest_convergence_ms == 0


def test_direction_result_handles_missing_ports_and_empty():
    rec = outage_recording(0)
    d = direction_result(rec.samples, "x", "g", 5, 6)  # ports not in the stats
    assert d.tx_packets == 0 and d.outages == []
    empty = Recording(**{**rec.model_dump(), "samples": []})
    a = analyze(empty)
    assert a.directions == [] and a.samples == 0


def test_stream_just_stopped_with_lagging_rx_claims_no_loss():
    """CI: one reading after the stop, RX not yet caught up -> not final, no loss."""
    rec = outage_recording(0)
    rec.samples[0].pgids = PgidStats(timestamp=0, flow=[FlowStats(pg_id=7, tx_pps=0)])
    rec.samples[-2].pgids = PgidStats(
        timestamp=0, flow=[FlowStats(pg_id=7, tx_pkts=4500, rx_pkts=4480, tx_pps=500)]
    )
    rec.samples[-1].pgids = PgidStats(
        timestamp=0, flow=[FlowStats(pg_id=7, tx_pkts=5000, rx_pkts=4879, tx_pps=0)]
    )
    (s7,) = analyze(rec).streams
    assert (s7.lost_packets, s7.settled, s7.convergence_ms) == (0, False, None)
