"""Turn a recording into results (#31): loss and convergence per direction, per pg_id
stream, port errors, link changes, latency, ASTF flows.

Convergence time is loss-derived (RFC 6412): packets lost / send rate. With a constant send
rate this gives millisecond resolution, although samples come once a second. Outage windows
(seconds in which the receiver got less than OUTAGE_RATIO of what was sent) say *when*.
"""

from __future__ import annotations

from collections.abc import Iterable

from .model import (
    Analysis,
    AstfResult,
    DirectionResult,
    Outage,
    PortResult,
    Recording,
    Sample,
    StreamResult,
)

OUTAGE_RATIO = 0.9  # an interval counts as outage when RX < 90 % of TX
MIN_TX_PER_INTERVAL = 1  # ignore intervals that sent nothing


def _pairs(rec: Recording) -> list[tuple[str, str, int, int]]:
    """(label, group, tx_port, rx_port) for every sending direction of every port group."""
    out = []
    for g in rec.setup.port_groups:
        for s, d in zip(g.src, g.dst, strict=True):
            out.append((f"{g.name}: {s} → {d}", g.name, s, d))
            if g.bidirectional:
                out.append((f"{g.name}: {d} → {s}", g.name, d, s))
    return out


def _deltas(samples: list[Sample], port: int, field: str) -> list[int | None]:
    """Counter growth per interval; None where the counter went back (cleared)."""
    out: list[int | None] = []
    for a, b in zip(samples, samples[1:], strict=False):
        pa, pb = a.stats.ports.get(port), b.stats.ports.get(port)
        if pa is None or pb is None:
            out.append(None)
            continue
        d = getattr(pb, field) - getattr(pa, field)
        out.append(d if d >= 0 else None)
    return out


def direction_result(
    samples: list[Sample], label: str, group: str, tx: int, rx: int
) -> DirectionResult:
    dtx = _deltas(samples, tx, "opackets")
    drx = _deltas(samples, rx, "ipackets")
    res = DirectionResult(label=label, group=group, tx_port=tx, rx_port=rx)
    active_time = 0.0
    current: list[int] = []  # indexes of intervals in the current outage

    def close() -> None:
        if not current:
            return
        lost = sum(max(0, (dtx[i] or 0) - (drx[i] or 0)) for i in current)
        sent = sum(dtx[i] or 0 for i in current)
        secs = sum(samples[i + 1].t - samples[i].t for i in current) or 1.0
        pps = sent / secs
        res.outages.append(
            Outage(
                start=samples[current[0]].t,
                end=samples[current[-1] + 1].t,
                lost_packets=lost,
                tx_pps=pps,
                convergence_ms=(lost / pps * 1000) if pps else 0.0,
            )
        )
        current.clear()

    for i, (t, r) in enumerate(zip(dtx, drx, strict=True)):
        if t is None or r is None:  # counters cleared in between
            close()
            continue
        res.tx_packets += t
        res.rx_packets += r
        if t >= MIN_TX_PER_INTERVAL:
            active_time += samples[i + 1].t - samples[i].t
        if t >= MIN_TX_PER_INTERVAL and r < OUTAGE_RATIO * t:
            current.append(i)
        else:
            close()
    close()
    res.lost_packets = max(0, res.tx_packets - res.rx_packets)
    res.loss_pct = res.lost_packets / res.tx_packets * 100 if res.tx_packets else 0.0
    res.avg_tx_pps = res.tx_packets / active_time if active_time else 0.0
    res.convergence_ms = res.lost_packets / res.avg_tx_pps * 1000 if res.avg_tx_pps else 0.0
    return res


def _sum(deltas: Iterable[int | None]) -> int:
    return sum(d for d in deltas if d is not None)


def port_results(rec: Recording) -> list[PortResult]:
    s = rec.samples
    ids = sorted({p for smp in s for p in smp.stats.ports})
    out = []
    for p in ids:
        r = PortResult(port=p, name=rec.setup.port_names.get(p))
        r.tx_packets = _sum(_deltas(s, p, "opackets"))
        r.rx_packets = _sum(_deltas(s, p, "ipackets"))
        r.tx_bytes = _sum(_deltas(s, p, "obytes"))
        r.rx_bytes = _sum(_deltas(s, p, "ibytes"))
        r.tx_errors = _sum(_deltas(s, p, "oerrors"))
        r.rx_errors = _sum(_deltas(s, p, "ierrors"))
        r.max_tx_pps = max(
            (smp.stats.ports[p].tx_pps for smp in s if p in smp.stats.ports), default=0
        )
        r.max_rx_pps = max(
            (smp.stats.ports[p].rx_pps for smp in s if p in smp.stats.ports), default=0
        )
        last: bool | None = None
        for smp in s:
            link = next((x.link_up for x in smp.ports if x.port_id == p), None)
            if link is None:
                continue
            if last is not None and link != last:
                r.link_changes.append((smp.t, link))
            last = link
        out.append(r)
    return out


def stream_results(rec: Recording) -> list[StreamResult]:
    """pg_id streams: loss from flow counters (first vs last sample), latency at the end."""
    with_pg = [smp.pgids for smp in rec.samples if smp.pgids is not None]
    if not with_pg:
        return []
    first, last = with_pg[0], with_pg[-1]
    out: dict[int, StreamResult] = {}
    ids = sorted({f.pg_id for pg in with_pg for f in pg.flow})
    for pg_id in ids:
        series = [f for pg in with_pg for f in pg.flow if f.pg_id == pg_id]
        rates = [f.tx_pps for f in series if f.tx_pps > 0]
        pps = sum(rates) / len(rates) if rates else 0.0
        # TRex counts a stream's TX and RX at slightly different moments: only once it has
        # stopped sending are tx - rx real losses. Use the last such reading (#31).
        # "Stopped" alone is not enough: the RX counter lags the stop by a fraction of a
        # second (seen in CI). Final = two readings after the stop with the same counters.
        last_sending = max((i for i, f in enumerate(series) if f.tx_pps > 0), default=-1)
        after = [f for f in series[last_sending + 1 :] if f.tx_pps == 0]
        settled = [
            b
            for a, b in zip(after, after[1:], strict=False)
            if (a.tx_pkts, a.rx_pkts) == (b.tx_pkts, b.rx_pkts)
        ]
        base = series[0]
        end = settled[-1] if settled else series[-1]
        base_tx, base_rx = (base.tx_pkts, base.rx_pkts) if base is not end else (0, 0)
        if base.tx_pps > 0 or end.tx_pkts < base_tx or end.rx_pkts < base_rx:
            base_tx = base_rx = 0  # started mid-run or cleared: use the totals
        tx, rx = end.tx_pkts - base_tx, end.rx_pkts - base_rx
        lost = max(0, tx - rx) if settled else 0
        out[pg_id] = StreamResult(
            pg_id=pg_id,
            tx_packets=tx,
            rx_packets=rx,
            lost_packets=lost,
            settled=bool(settled),
            tx_pps=pps,
            convergence_ms=lost / pps * 1000 if pps and settled else None,
        )
    l0 = {x.pg_id: x for x in first.latency}
    for lat in last.latency:
        r = out.setdefault(lat.pg_id, StreamResult(pg_id=lat.pg_id))
        a = l0.get(lat.pg_id)

        def grew(field: str, a=a, lat=lat) -> int:
            now, before = getattr(lat, field), getattr(a, field) if a else 0
            return now - before if now >= before else now

        max_seen = max(
            (x.last_max for pg in with_pg for x in pg.latency if x.pg_id == lat.pg_id),
            default=0.0,
        )
        r.latency_min_us = lat.total_min or None
        r.latency_avg_us = lat.average or None
        r.latency_max_us = max(lat.total_max, max_seen) or None
        r.jitter_us = lat.jitter or None
        r.dropped = grew("dropped")
        r.out_of_order = grew("out_of_order")
        r.duplicates = grew("dup")
        r.seq_too_high = grew("seq_too_high")
        r.seq_too_low = grew("seq_too_low")
    return [out[k] for k in sorted(out)]


def astf_result(rec: Recording) -> AstfResult | None:
    with_astf = [smp.astf for smp in rec.samples if smp.astf is not None]
    if not with_astf:
        return None
    first, last = with_astf[0], with_astf[-1]
    errors: dict[str, int] = {}
    for side, s0, s1 in (
        ("client", first.client, last.client),
        ("server", first.server, last.server),
    ):
        for k, v in s1.errors.items():
            d = v - s0.errors.get(k, 0)
            if d > 0:
                errors[f"{side} {k}"] = d
    lat = [x.max_usec for a in with_astf for x in a.latency if x.rx_pkts]
    return AstfResult(
        client_connects=max(0, last.client.connects - first.client.connects),
        server_connects=max(0, last.server.connects - first.server.connects),
        max_active_flows=max(a.client.active_flows for a in with_astf),
        max_cps=max(a.cps for a in with_astf),
        errors=errors,
        latency_max_us=max(lat) if lat else None,
    )


def analyze(rec: Recording) -> Analysis:
    s = rec.samples
    duration = (rec.stopped_at or (s[-1].t if s else rec.started_at)) - rec.started_at
    directions = [direction_result(s, *p) for p in _pairs(rec)] if len(s) > 1 else []
    ports = port_results(rec) if len(s) > 1 else []
    streams = stream_results(rec)
    astf = astf_result(rec)
    # the headline convergence comes from the port counters per direction only: per-stream
    # flow statistics can undercount RX (seen with TRex --software in CI: 0 lost on the
    # ports, ~190 "lost" in a pg_id stream), so they stay in the streams table
    convergences = [o.convergence_ms for d in directions for o in d.outages]
    latencies = [st.latency_max_us for st in streams if st.latency_max_us] + (
        [astf.latency_max_us] if astf and astf.latency_max_us else []
    )
    # "Clear counters" during the recording: intervals in which any port's counters went back
    port_ids = sorted({p for smp in s for p in smp.stats.ports})
    per_port = [_deltas(s, p, f) for p in port_ids for f in ("opackets", "ipackets")]
    resets = sum(1 for i in range(max(0, len(s) - 1)) if any(d[i] is None for d in per_port))
    return Analysis(
        duration_s=max(0.0, duration),
        samples=len(s),
        directions=directions,
        ports=ports,
        streams=streams,
        astf=astf,
        total_lost=sum(d.lost_packets for d in directions),
        total_errors=sum(p.tx_errors + p.rx_errors for p in ports)
        + sum(astf.errors.values() if astf else []),
        longest_convergence_ms=max(convergences, default=0.0),
        max_latency_us=max(latencies) if latencies else None,
        counter_resets=resets,
    )
