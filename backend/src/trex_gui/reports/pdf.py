"""PDF test report (#31, D-028), rendered on the GUI server with ReportLab.

Layout (#32, D-029): a cover page (title band, verdict, key figures, the test at a glance,
the note, contents), then every section on a page of its own: test setup (server, ports,
groups, LLDP/CDP neighbors), traffic actions, loss and convergence (outages, charts), pg_id
streams and latency, ASTF, port counters and link changes, events, method.

Charts follow the UI's validated palette (D-020): colour follows the port, fixed order,
legend always for >= 2 series plus direct end labels, one y-axis, recessive grid. Outage
windows are a neutral band (status colours stay reserved).
"""

from __future__ import annotations

import math
import os
from datetime import datetime, timezone
from io import BytesIO

import reportlab
from reportlab.graphics.shapes import Drawing, Line, PolyLine, Rect, String
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    Flowable,
    KeepTogether,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)
from reportlab.platypus.tableofcontents import TableOfContents

from .. import __version__
from ..adapter.models import Event
from .analysis import OUTAGE_RATIO
from .model import Analysis, Recording

# --- fonts: Bitstream Vera (bundled with ReportLab): Latin text, µ, –, · -------------------
_FONT_DIR = os.path.join(os.path.dirname(reportlab.__file__), "fonts")
FONT, FONT_BOLD = "Vera", "VeraBd"
if FONT not in pdfmetrics.getRegisteredFontNames():
    pdfmetrics.registerFont(TTFont(FONT, os.path.join(_FONT_DIR, "Vera.ttf")))
    pdfmetrics.registerFont(TTFont(FONT_BOLD, os.path.join(_FONT_DIR, "VeraBd.ttf")))
_CMAP = TTFont("VeraCmap", os.path.join(_FONT_DIR, "Vera.ttf")).face.charToGlyph
_ARROWS = {"↔": "<->", "→": "->", "←": "<-", "⇄": "<->"}


def text(s: object) -> str:
    """Text the embedded font can show: arrows as ASCII, anything else missing as '?'.
    Also escaped for Paragraph markup."""
    out = []
    for ch in str(s):
        ch = _ARROWS.get(ch, ch)
        if len(ch) == 1 and ord(ch) >= 32 and ord(ch) not in _CMAP:
            ch = "?"
        out.append(ch)
    return "".join(out).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


# --- palette (light, validated against #ffffff; same as the UI, D-020) ----------------------
SERIES = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948"]
OTHER = "#8a8f98"
INK, MUTED, GRID, BAND = "#1f2328", "#59636e", "#e3e6ea", "#eef0f3"
# page chrome (#32): a dark title band, the UI accent, soft fills for tiles and table heads
COVER, ACCENT, TILE, HEAD, ZEBRA = "#14202e", "#2a78d6", "#f3f6fa", "#e9eef5", "#f8fafc"
# status (reserved, never a series; always with words): good / critical
GOOD, CRITICAL = "#0aac23", "#dc3c3d"


def events_in_window(rec: Recording, t0: float, t1: float) -> list[Event]:
    """Only the events that happened while recording (#38)."""
    return [e for e in rec.events if t0 <= e.timestamp <= t1]


def counter_rate(rec: Recording, port: int, field: str) -> list[tuple[float, float]]:
    """Packets per second per interval from a port's counter (gaps where it was cleared)."""
    pts: list[tuple[float, float]] = []
    for a, b in zip(rec.samples, rec.samples[1:], strict=False):
        pa, pb = a.stats.ports.get(port), b.stats.ports.get(port)
        dt = b.t - a.t
        if pa is None or pb is None or dt <= 0:
            continue
        d = getattr(pb, field) - getattr(pa, field)
        if d >= 0:
            pts.append((b.t, d / dt))
    return pts


def port_color(port: int, ports: list[int]) -> str:
    """Colour follows the port: slot by the port's position among all ports."""
    order = sorted(ports)
    i = order.index(port) if port in order else len(SERIES)
    return SERIES[i] if i < len(SERIES) else OTHER


# --- formatting --------------------------------------------------------------------------------
def fmt_int(v: float | int | None) -> str:
    return "—" if v is None else f"{round(v):,}"


def fmt_ms(v: float | None) -> str:
    if v is None:
        return "—"
    return f"{v / 1000:.2f} s" if v >= 10_000 else f"{v:,.1f} ms"


def fmt_us(v: float | None) -> str:
    if v is None:
        return "—"
    return f"{v / 1000:.2f} ms" if v >= 1000 else f"{v:.0f} µs"


def tile_ms(v: float | None) -> str:
    """Short duration for a cover tile: 850 ms, 2.35 s, 0.42 ms."""
    if v is None:
        return "—"
    if v >= 1000:
        return f"{v / 1000:.2f} s"
    return f"{v:.0f} ms" if v >= 10 else f"{v:.2f} ms"


def tile_value(v: str) -> str:
    """Tile markup: the number large, its unit smaller ("2.35 s")."""
    num, _, unit = v.rpartition(" ")
    if num and unit.isalpha():
        return f'{text(num)}<font size="10"> {text(unit)}</font>'
    return text(v)


def fmt_rate(v: float) -> str:
    for div, unit in ((1e9, "G"), (1e6, "M"), (1e3, "k")):
        if abs(v) >= div:
            return f"{v / div:.2f} {unit}pps"
    return f"{v:.0f} pps"


def fmt_rel(t: float, t0: float) -> str:
    s = max(0.0, t - t0)
    return f"+{int(s // 60):02d}:{s % 60:04.1f}"


def _local(t: float) -> datetime:
    try:
        return datetime.fromtimestamp(t).astimezone()
    except (OSError, OverflowError, ValueError):  # e.g. tiny test timestamps on Windows
        return datetime.fromtimestamp(t, tz=timezone.utc)


def clock_reference(rec: Recording) -> tuple[float, str]:
    """(seconds to add to a GUI time to get reference time, text for the report) (#39)."""
    ok = [x for x in rec.timeref if x.ok]
    if not rec.timeref:
        return 0.0, "none set: times are the GUI server's clock"
    if not ok:
        last = rec.timeref[-1]
        return 0.0, f"{last.source.upper()} not available ({last.message}): GUI server clock"
    offsets = sorted(x.offset_ms for x in ok)
    off_ms = offsets[len(offsets) // 2]  # median of the measurements
    first = ok[0]
    n = f"measured {len(ok)}x" + (
        f", {len(rec.timeref) - len(ok)} failed" if len(ok) < len(rec.timeref) else ""
    )
    if first.source == "ptp":
        worst = max(abs(x.ptp_master_offset_ns or 0) for x in ok)
        state = first.ptp_port_state or "?"
        return 0.0, (
            f"{first.reference}, port {state}, offset to master up to {worst:,} ns ({n}); "
            "the GUI server's clock follows PTP"
        )
    unc = max((x.uncertainty_ms or 0) for x in ok)
    spread = offsets[-1] - offsets[0]
    return off_ms / 1000, (
        f"{first.reference}: GUI server clock offset {off_ms:+.1f} ms "
        f"(±{unc:.1f} ms, drift {spread:.1f} ms; {n}). Times are reference times"
    )


def fmt_clock(t: float) -> str:
    """Wall clock with milliseconds, for matching against other logs (#39)."""
    d = _local(t)
    return d.strftime("%H:%M:%S.") + f"{d.microsecond // 1000:03d}"


def fmt_abs(t: float) -> str:
    return _local(t).strftime("%Y-%m-%d %H:%M:%S %Z")


# --- styles ---------------------------------------------------------------------------------
def _styles() -> dict[str, ParagraphStyle]:
    base = ParagraphStyle("base", fontName=FONT, fontSize=8.5, leading=11.5, textColor=INK)
    return {
        "base": base,
        "cover_title": ParagraphStyle(
            "cover_title", base, fontName=FONT_BOLD, fontSize=24, leading=29, textColor="#ffffff"
        ),
        "cover_kicker": ParagraphStyle(
            "cover_kicker", base, fontName=FONT_BOLD, fontSize=8, leading=10, textColor="#9fc3ef"
        ),
        "cover_sub": ParagraphStyle(
            "cover_sub", base, fontSize=9.5, leading=13, textColor="#d5dde7"
        ),
        "h1": ParagraphStyle(
            "h1", base, fontName=FONT_BOLD, fontSize=18, leading=22, spaceAfter=2, keepWithNext=1
        ),
        "kicker": ParagraphStyle(
            "kicker", base, fontName=FONT_BOLD, fontSize=7.5, leading=9, textColor=ACCENT
        ),
        "h2": ParagraphStyle(
            "h2",
            base,
            fontName=FONT_BOLD,
            fontSize=10.5,
            leading=13,
            spaceBefore=12,
            spaceAfter=5,
            keepWithNext=1,
        ),
        "muted": ParagraphStyle("muted", base, textColor=MUTED, fontSize=7.5, leading=10),
        "cell": ParagraphStyle("cell", base, fontSize=7.5, leading=9.5, alignment=TA_LEFT),
        "head": ParagraphStyle(
            "head", base, fontName=FONT_BOLD, fontSize=7, leading=9, textColor=MUTED
        ),
        "tile_value": ParagraphStyle(
            "tile_value", base, fontName=FONT_BOLD, fontSize=17, leading=21
        ),
        "tile_label": ParagraphStyle("tile_label", base, fontSize=7, leading=9, textColor=MUTED),
        "verdict": ParagraphStyle("verdict", base, fontName=FONT_BOLD, fontSize=11, leading=14),
        "toc": ParagraphStyle("toc", base, fontSize=9.5, leading=17),
    }


def _table(
    rows: list[list[object]],
    widths: list[float],
    num_cols: tuple[int, ...] = (),
    header: bool = True,
) -> Table:
    """Modern table: soft header band, zebra rows, no vertical rules. ``header=False``:
    a key/value list (first column as labels)."""
    st = _styles()
    data = [
        [
            Paragraph(
                text(c),
                st["head" if (r == 0 if header else ci == 0) else "cell"],
            )
            if not isinstance(c, Paragraph)
            else c
            for ci, c in enumerate(row)
        ]
        for r, row in enumerate(rows)
    ]
    t = Table(data, colWidths=widths, repeatRows=1 if header else 0, hAlign="LEFT")
    first = 1 if header else 0
    style = [
        ("ROWBACKGROUNDS", (0, first), (-1, -1), [colors.white, colors.HexColor(ZEBRA)]),
        ("LINEBELOW", (0, -1), (-1, -1), 0.5, colors.HexColor(GRID)),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
    ]
    if header:
        style.append(("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(HEAD)))
    for c in num_cols:
        style.append(("ALIGN", (c, 0), (c, -1), "RIGHT"))
    t.setStyle(TableStyle(style))
    return t


class _Section(Flowable):
    """A section head on a new page: small accent number, large title, accent rule.
    Reports itself to the contents list on the cover."""

    def __init__(self, number: int, title: str) -> None:
        super().__init__()
        self.number, self.title = number, title

    def wrap(self, avail_w: float, avail_h: float) -> tuple[float, float]:
        self.width = avail_w
        return avail_w, 44

    def draw(self) -> None:
        c = self.canv
        c.setFillColor(colors.HexColor(ACCENT))
        c.setFont(FONT_BOLD, 8)
        c.drawString(0, 34, f"SECTION {self.number:02d}")
        c.setFillColor(colors.HexColor(INK))
        c.setFont(FONT_BOLD, 18)
        c.drawString(0, 12, plain(self.title))
        c.setStrokeColor(colors.HexColor(ACCENT))
        c.setLineWidth(2)
        c.line(0, 2, 28, 2)
        c.setStrokeColor(colors.HexColor(GRID))
        c.setLineWidth(0.5)
        c.line(30, 2, self.width, 2)


def plain(s: object) -> str:
    """text() for the canvas: no Paragraph escaping."""
    return text(s).replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")


class _ReportDoc(SimpleDocTemplate):
    def afterFlowable(self, flowable: object) -> None:  # noqa: N802 (ReportLab API)
        if isinstance(flowable, _Section):
            self.notify("TOCEntry", (0, f"{flowable.number:02d}   {flowable.title}", self.page))


# --- charts --------------------------------------------------------------------------------
def _nice_ticks(lo: float, hi: float, n: int = 4) -> list[float]:
    if hi <= lo:
        hi = lo + 1
    raw = (hi - lo) / n
    mag = 10 ** math.floor(math.log10(raw))
    step = next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw)
    ticks = [math.floor(lo / step) * step]
    while ticks[-1] < hi - 1e-12:
        ticks.append(round(ticks[-1] + step, 10))
    return ticks


def line_chart(
    series: list[tuple[str, str, list[tuple[float, float]]]],
    *,
    t0: float,
    t1: float,
    y_label: str,
    y_fmt,
    bands: list[tuple[float, float]] = (),
    width: float = 170 * mm,
    height: float = 52 * mm,
) -> Drawing:
    """Time on x (seconds from the start), one y-axis, legend + end labels, outage bands."""
    d = Drawing(width, height)
    left, right, top, bottom = 46, 70, 24, 18  # top: legend row + outage labels
    pw, ph = width - left - right, height - top - bottom
    ymax = max((y for _, _, pts in series for _, y in pts), default=0) or 1
    yt = _nice_ticks(0, ymax)
    ytop = yt[-1]
    span = max(t1 - t0, 1.0)
    xt = _nice_ticks(0, span, 6)

    def X(t: float) -> float:
        return left + (t - t0) / span * pw

    def Y(v: float) -> float:
        return bottom + v / ytop * ph

    for a, b in bands:  # outage windows behind everything
        x0, x1 = max(X(a), left), min(X(b), left + pw)
        if x1 > x0:
            d.add(Rect(x0, bottom, x1 - x0, ph, fillColor=colors.HexColor(BAND), strokeColor=None))
            d.add(
                String(
                    x0 + 2,
                    bottom + ph + 3,  # above the plot: never under a line
                    "outage",
                    fontName=FONT,
                    fontSize=6,
                    fillColor=colors.HexColor(MUTED),
                )
            )
    for v in yt:  # recessive grid + y labels
        d.add(Line(left, Y(v), left + pw, Y(v), strokeColor=colors.HexColor(GRID), strokeWidth=0.4))
        d.add(
            String(
                left - 3,
                Y(v) - 2.5,
                y_fmt(v),
                fontName=FONT,
                fontSize=6,
                fillColor=colors.HexColor(MUTED),
                textAnchor="end",
            )
        )
    for v in xt:
        if v > span + 1e-9:
            continue
        d.add(
            String(
                X(t0 + v),
                bottom - 9,
                f"{int(v // 60)}:{int(v % 60):02d}",
                fontName=FONT,
                fontSize=6,
                fillColor=colors.HexColor(MUTED),
                textAnchor="middle",
            )
        )
    d.add(
        Line(left, bottom, left + pw, bottom, strokeColor=colors.HexColor(MUTED), strokeWidth=0.5)
    )
    d.add(
        String(
            left, height - 8, y_label, fontName=FONT, fontSize=6.5, fillColor=colors.HexColor(MUTED)
        )
    )
    # series: 1.4 pt lines, end labels for <= 4 series (dataviz: direct labels + legend)
    ends: list[float] = []
    for i, (name, color, pts) in enumerate(series):
        if len(pts) < 2:
            continue
        flat: list[float] = []
        for t, v in pts:
            flat += [X(t), Y(v)]
        d.add(
            PolyLine(
                flat,
                strokeColor=colors.HexColor(color),
                # the first line wider: where lines coincide (no loss) both stay visible
                strokeWidth=2.6 if i == 0 and len(series) > 1 else 1.2,
                strokeLineJoin=1,
                strokeLineCap=1,
            )
        )
        if len(series) <= 4:
            y = Y(pts[-1][1])
            while any(abs(y - e) < 8 for e in ends):  # keep end labels apart
                y += 8
            ends.append(y)
            d.add(
                String(
                    left + pw + 4,
                    y - 2.5,
                    name[:22],
                    fontName=FONT,
                    fontSize=6,
                    fillColor=colors.HexColor(INK),
                )
            )
    if len(series) >= 2:  # legend: always for >= 2 series, swatch + name in text ink
        x = left + 4 + len(y_label) * 3.4 + 14
        for name, color, _ in series:
            d.add(Rect(x, height - 7.5, 8, 2.5, fillColor=colors.HexColor(color), strokeColor=None))
            d.add(
                String(
                    x + 11,
                    height - 9,
                    name,
                    fontName=FONT,
                    fontSize=6,
                    fillColor=colors.HexColor(INK),
                )
            )
            x += 11 + len(name) * 3.4 + 10
    return d


METHOD = (
    "The GUI server sampled TRex's counters once per second for the whole recording. "
    "Directions come from the port groups (source port -> destination port it is "
    "cabled to; both ways when bidirectional). Loss = packets sent by the source "
    "minus packets received at the destination. An outage is a run of seconds in "
    "which the destination received less than {ratio} of what the source sent. "
    "Convergence time is loss-derived (RFC 6412): lost packets divided by the send "
    "rate. With a constant rate this resolves milliseconds although samples come once"
    " a second; the outage window itself is only as fine as the samples. For streams "
    "with flow statistics (pg_id) TRex also counts per stream, once the stream has "
    "stopped and its counters are final; in software mode its RX count can fall short, "
    "so loss and convergence in the summary come from the port counters. Latency "
    "streams add min/avg/max latency, jitter and sequence errors. Intervals in which counters "
    "were cleared are left out. "
)


# --- the report -----------------------------------------------------------------------------
COVER_BAND = 78 * mm


def render(rec: Recording, a: Analysis) -> bytes:
    st = _styles()
    buf = BytesIO()
    doc = _ReportDoc(
        buf,
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=22 * mm,
        bottomMargin=18 * mm,
        title=rec.title,
        author="TRex GUI",
        subject=f"TRex test report: {rec.setup.server_name}",
        creator=f"TRex GUI {__version__}",
    )
    W = doc.width - 12  # the frame keeps 6 pt padding on each side
    t0 = rec.started_at
    t1 = rec.stopped_at or (rec.samples[-1].t if rec.samples else t0)
    info = rec.setup.info
    port_ids = sorted({p.port_id for p in rec.setup.ports}) or sorted(
        {p for s in rec.samples for p in s.stats.ports}
    )
    out: list[object] = []
    numbers = iter(range(1, 100))
    clk, clk_text = clock_reference(rec)  # NTP/PTP (#39)

    def section(title: str) -> None:
        out.append(PageBreak())
        out.append(_Section(next(numbers), title))
        out.append(Spacer(1, 10))

    # --- cover: the title band is drawn by the page template (below) ---------------------------
    outages = sum(len(d.outages) for d in a.directions)
    out.append(Spacer(1, COVER_BAND - doc.topMargin + 8 * mm))
    clean = not a.total_lost and not a.total_errors and not outages
    if clean:
        verdict = "Clean run: no packet loss, no errors"
    else:
        parts = []
        if a.total_lost:
            parts.append(f"{fmt_int(a.total_lost)} packets lost")
        if outages:
            parts.append(f"{outages} outage{'s' if outages != 1 else ''}")
        if a.longest_convergence_ms:
            parts.append(f"longest convergence {fmt_ms(a.longest_convergence_ms)}")
        if a.total_errors:
            parts.append(f"{fmt_int(a.total_errors)} errors")
        verdict = "Check: " + ", ".join(parts)
    banner = Table(
        [[Paragraph(text(verdict), st["verdict"])]],
        colWidths=[W],
        style=TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(TILE)),
                ("LINEBEFORE", (0, 0), (0, -1), 4, colors.HexColor(GOOD if clean else CRITICAL)),
                ("TOPPADDING", (0, 0), (-1, -1), 9),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 9),
                ("LEFTPADDING", (0, 0), (-1, -1), 12),
            ]
        ),
    )
    out.append(banner)
    out.append(Spacer(1, 6 * mm))

    kpis = [
        ("Lost packets", fmt_int(a.total_lost)),
        ("Outages", str(outages)),
        ("Longest convergence", tile_ms(a.longest_convergence_ms or None)),
        ("Max latency", tile_ms(a.max_latency_us / 1000 if a.max_latency_us else None)),
        ("Errors", fmt_int(a.total_errors)),
    ]
    gap = 3 * mm
    tile_w = (W - gap * (len(kpis) - 1)) / len(kpis)
    cells, widths = [], []
    for i, (label, value) in enumerate(kpis):
        if i:
            cells.append("")
            widths.append(gap)
        cells.append(
            [
                Paragraph(tile_value(value), st["tile_value"]),
                Paragraph(text(label), st["tile_label"]),
            ]
        )
        widths.append(tile_w)
    tile_style = [
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 10),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
        ("LEFTPADDING", (0, 0), (-1, -1), 9),
    ]
    for c in range(0, len(cells), 2):
        tile_style += [
            ("BACKGROUND", (c, 0), (c, 0), colors.HexColor(TILE)),
            ("LINEABOVE", (c, 0), (c, 0), 2, colors.HexColor(ACCENT)),
        ]
    out.append(Table([cells], colWidths=widths, style=TableStyle(tile_style), hAlign="LEFT"))

    out.append(Paragraph("The test at a glance", st["h2"]))
    glance = [
        ["Server", f"{rec.setup.server_name} ({rec.setup.host}:{rec.setup.sync_port})"],
        [
            "TRex",
            " · ".join(
                x
                for x in (
                    info.version if info else None,
                    {"STL": "Stateless (STL)", "ASTF": "Advanced Stateful (ASTF)"}.get(
                        info.mode, info.mode
                    )
                    if info
                    else None,
                    f"{info.port_count} ports" if info else None,
                )
                if x
            )
            or "—",
        ],
        ["Recorded", f"{fmt_abs(t0 + clk)} – {_local(t1 + clk).strftime('%H:%M:%S')}"],
        ["Time reference", clk_text],
        ["Duration / samples", f"{a.duration_s:.0f} s / {a.samples}"],
        ["Directions measured", str(len(a.directions))],
        ["User", rec.setup.username],
    ]
    if a.counter_resets:
        glance.append(["Counters cleared during the test", str(a.counter_resets)])
    out.append(_table(glance, [W * 0.3, W * 0.7], header=False))
    if rec.note:
        out.append(Paragraph("Note", st["h2"]))
        out.append(
            Table(
                [[Paragraph(text(rec.note), st["base"])]],
                colWidths=[W],
                style=TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(TILE)),
                        ("LEFTPADDING", (0, 0), (-1, -1), 10),
                        ("TOPPADDING", (0, 0), (-1, -1), 7),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
                    ]
                ),
            )
        )
    out.append(Paragraph("Contents", st["h2"]))
    toc = TableOfContents()
    toc.levelStyles = [st["toc"]]
    toc.dotsMinLevel = 0
    out.append(toc)

    # --- setup -----------------------------------------------------------------------------
    section("Test setup")
    out.append(
        _table(
            [
                ["Server", "Address", "TRex", "Mode", "Ports", "User"],
                [
                    rec.setup.server_name,
                    f"{rec.setup.host}:{rec.setup.sync_port}",
                    info.version if info else "—",
                    {"STL": "Stateless (STL)", "ASTF": "Advanced Stateful (ASTF)"}.get(
                        info.mode if info else "", info.mode if info else "—"
                    ),
                    str(info.port_count) if info else "—",
                    rec.setup.username,
                ],
            ],
            [W * 0.2, W * 0.2, W * 0.12, W * 0.24, W * 0.08, W * 0.16],
        )
    )
    roles: dict[int, tuple[str, str]] = {}
    for g in rec.setup.port_groups:
        for s, dst in zip(g.src, g.dst, strict=True):
            roles[s] = (g.name, f"source -> {dst}")
            roles[dst] = (g.name, f"destination <- {s}")
    if rec.setup.ports:
        out.append(Paragraph("Ports", st["h2"]))
        rows = [["Port", "Name", "Group", "Role", "Link", "Speed", "Driver", "MAC"]]
        for p in rec.setup.ports:
            g, role = roles.get(p.port_id, ("—", "—"))
            rows.append(
                [
                    p.port_id,
                    rec.setup.port_names.get(p.port_id, "—"),
                    g,
                    role,
                    "up" if p.link_up else "down" if p.link_up is False else "?",
                    f"{p.speed_gbps:g} Gb/s" if p.speed_gbps else "—",
                    p.driver or "—",
                    p.src_mac or "—",
                ]
            )
        out.append(_table(rows, [W * x for x in (0.06, 0.15, 0.13, 0.17, 0.07, 0.1, 0.12, 0.2)]))
    neighbors = [(p.port_id, n) for p in rec.setup.ports for n in p.neighbors]
    if neighbors:
        out.append(Paragraph("Connected devices (LLDP/CDP)", st["h2"]))
        rows = [
            [
                "Port",
                "Protocol",
                "System",
                "Neighbor port",
                "Description",
                "Mgmt address",
                "Platform / software",
            ]
        ]
        for pid, n in neighbors:
            rows.append(
                [
                    pid,
                    n.protocol,
                    n.system_name or n.chassis_id or "—",
                    n.port_id or "—",
                    n.port_description or "—",
                    n.management_address or "—",
                    " · ".join(x for x in (n.platform, n.system_description) if x) or "—",
                ]
            )
        out.append(_table(rows, [W * x for x in (0.06, 0.08, 0.17, 0.14, 0.17, 0.13, 0.25)]))

    # traffic actions
    section("Traffic")
    if rec.actions:
        rows = [["Time", "Action", "Details"]]
        for act in rec.actions:
            det = ", ".join(
                f"{k}={v}" for k, v in act.details.items() if v not in (None, "", {}, [])
            )
            rows.append([fmt_rel(act.t, t0), act.text, det or "—"])
        out.append(_table(rows, [W * 0.1, W * 0.3, W * 0.6]))
    else:
        out.append(
            Paragraph(
                "No traffic actions were taken in the GUI during the recording (traffic may have "
                "been started before or by another tool).",
                st["muted"],
            )
        )

    # results: loss and convergence per direction
    section("Loss and convergence")
    if a.directions:
        rows = [["Direction", "Sent", "Received", "Lost", "Loss", "Outages", "Convergence"]]
        for dr in a.directions:
            rows.append(
                [
                    dr.label,
                    fmt_int(dr.tx_packets),
                    fmt_int(dr.rx_packets),
                    fmt_int(dr.lost_packets),
                    f"{dr.loss_pct:.3f} %",
                    len(dr.outages),
                    fmt_ms(dr.convergence_ms) if dr.lost_packets else "—",
                ]
            )
        out.append(
            _table(
                rows,
                [W * x for x in (0.26, 0.13, 0.13, 0.11, 0.11, 0.11, 0.15)],
                (1, 2, 3, 4, 5, 6),
            )
        )
        outage_rows = [["Direction", "From", "To", "Window", "Lost", "Send rate", "Convergence"]]
        for dr in a.directions:
            for o in dr.outages:
                outage_rows.append(
                    [
                        dr.label,
                        fmt_rel(o.start, t0),
                        fmt_rel(o.end, t0),
                        f"{o.end - o.start:.1f} s",
                        fmt_int(o.lost_packets),
                        fmt_rate(o.tx_pps),
                        fmt_ms(o.convergence_ms),
                    ]
                )
        if len(outage_rows) > 1:
            out.append(Paragraph("Outages", st["h2"]))
            out.append(
                _table(
                    outage_rows,
                    [W * x for x in (0.28, 0.1, 0.1, 0.1, 0.12, 0.14, 0.16)],
                    (3, 4, 5, 6),
                )
            )
        # one chart per sending direction (at most 8; the tables hold all)
        for dr in [d for d in a.directions if d.tx_packets][:8]:
            # rates from the same counter deltas the loss analysis uses, so chart and
            # tables always agree
            sent = counter_rate(rec, dr.tx_port, "opackets")
            recv = counter_rate(rec, dr.rx_port, "ipackets")
            out.append(
                KeepTogether(
                    [
                        Paragraph(text(f"{dr.label}: sent vs received"), st["h2"]),
                        line_chart(
                            [
                                (
                                    f"Sent by port {dr.tx_port}",
                                    port_color(dr.tx_port, port_ids),
                                    sent,
                                ),
                                (
                                    f"Received at port {dr.rx_port}",
                                    port_color(dr.rx_port, port_ids),
                                    recv,
                                ),
                            ],
                            t0=t0,
                            t1=t1,
                            y_label="packets/s",
                            y_fmt=lambda v: fmt_rate(v).replace(" pps", ""),
                            bands=[(o.start, o.end) for o in dr.outages],
                            width=W,
                        ),
                    ]
                )
            )
    else:
        out.append(
            Paragraph(
                "No sending directions: no port groups (e.g. ASTF) or fewer than two samples.",
                st["muted"],
            )
        )

    # pg_id streams
    if a.streams:
        section("Streams (pg_id): flow counters and latency")
        rows = [
            [
                "pg_id",
                "Sent",
                "Received",
                "Lost",
                "Conv. time",
                "Min",
                "Avg",
                "Max",
                "Jitter",
                "Drops",
                "Out of order",
                "Dup",
            ]
        ]
        for s in a.streams:
            rows.append(
                [
                    s.pg_id,
                    fmt_int(s.tx_packets) if s.tx_packets else "—",
                    fmt_int(s.rx_packets) if s.tx_packets else "—",
                    (fmt_int(s.lost_packets) if s.settled else "still sending")
                    if s.tx_packets
                    else "—",
                    fmt_ms(s.convergence_ms) if s.lost_packets else "—",
                    fmt_us(s.latency_min_us),
                    fmt_us(s.latency_avg_us),
                    fmt_us(s.latency_max_us),
                    fmt_us(s.jitter_us),
                    fmt_int(s.dropped),
                    fmt_int(s.out_of_order),
                    fmt_int(s.duplicates),
                ]
            )
        out.append(
            _table(
                rows,
                [
                    W * x
                    for x in (0.07, 0.1, 0.1, 0.11, 0.09, 0.06, 0.06, 0.09, 0.07, 0.08, 0.1, 0.07)
                ],
                tuple(range(1, 12)),
            )
        )
        lat_ids = sorted({x.pg_id for s in rec.samples if s.pgids for x in s.pgids.latency})
        if lat_ids:
            lines = []
            for i, pg in enumerate(lat_ids[:8]):
                pts = [
                    (s.t, x.last_max)
                    for s in rec.samples
                    if s.pgids
                    for x in s.pgids.latency
                    if x.pg_id == pg
                ]
                lines.append((f"pg_id {pg}", SERIES[i], pts))
            unit_ms = max((y for _, _, pts in lines for _, y in pts), default=0) >= 1000
            out.append(
                KeepTogether(
                    [
                        Paragraph("Max latency per second", st["h2"]),
                        line_chart(
                            lines,
                            t0=t0,
                            t1=t1,
                            y_label="ms" if unit_ms else "µs",
                            y_fmt=(lambda v: f"{v / 1000:g}") if unit_ms else (lambda v: f"{v:g}"),
                            bands=[(o.start, o.end) for d in a.directions for o in d.outages],
                            width=W,
                        ),
                    ]
                )
            )

    # ASTF
    if a.astf:
        section("ASTF flows")
        rows = [
            ["Result", "Value"],
            ["Connections opened (client)", fmt_int(a.astf.client_connects)],
            ["Connections accepted (server)", fmt_int(a.astf.server_connects)],
            ["Max active flows", fmt_int(a.astf.max_active_flows)],
            ["Max connections/s", f"{a.astf.max_cps:.1f}"],
            ["Max latency", fmt_us(a.astf.latency_max_us)],
        ]
        rows += [[f"Error: {k}", fmt_int(v)] for k, v in sorted(a.astf.errors.items())]
        out.append(_table(rows, [W * 0.55, W * 0.45], (1,)))

    # ports
    if a.ports:
        section("Port counters")
        rows = [
            [
                "Port",
                "Name",
                "TX packets",
                "RX packets",
                "TX bytes",
                "RX bytes",
                "TX errors",
                "RX errors",
                "Max TX",
                "Max RX",
            ]
        ]
        for p in a.ports:
            rows.append(
                [
                    p.port,
                    p.name or "—",
                    fmt_int(p.tx_packets),
                    fmt_int(p.rx_packets),
                    fmt_int(p.tx_bytes),
                    fmt_int(p.rx_bytes),
                    fmt_int(p.tx_errors),
                    fmt_int(p.rx_errors),
                    fmt_rate(p.max_tx_pps),
                    fmt_rate(p.max_rx_pps),
                ]
            )
        out.append(
            _table(
                rows,
                [W * x for x in (0.06, 0.12, 0.11, 0.11, 0.12, 0.12, 0.08, 0.08, 0.1, 0.1)],
                tuple(range(2, 10)),
            )
        )
        changes = [(t, p.port, up) for p in a.ports for t, up in p.link_changes]
        if changes:
            out.append(Paragraph("Link changes", st["h2"]))
            out.append(
                _table(
                    [["Time", "Port", "Link"]]
                    + [
                        [fmt_rel(t, t0), port, "up" if up else "down"]
                        for t, port, up in sorted(changes)
                    ],
                    [W * 0.15, W * 0.1, W * 0.15],
                )
            )

    # events
    section("Events")
    events = events_in_window(rec, t0, t1)
    if events:
        rows = [["Time", "Clock", "Severity", "Source", "Message"]]
        for e in events[-300:]:
            rows.append(
                [
                    fmt_rel(e.timestamp, t0),
                    fmt_clock(e.timestamp + clk),
                    e.severity.value,
                    e.source,
                    e.message,
                ]
            )
        if len(events) > 300:
            out.append(Paragraph(f"Last 300 of {len(events)} events.", st["muted"]))
        out.append(
            Paragraph(
                text(
                    "Clock: when it happened, in "
                    + (
                        "reference time"
                        if any(x.ok for x in rec.timeref)
                        else "the GUI server's time"
                    )
                    + " with milliseconds, to match the logs of switches and DUTs."
                ),
                st["muted"],
            )
        )
        out.append(Spacer(1, 4))
        out.append(_table(rows, [W * 0.09, W * 0.13, W * 0.09, W * 0.09, W * 0.6]))
    else:
        out.append(Paragraph("No events.", st["muted"]))

    # method
    section("Method")
    out.append(
        Paragraph(
            text(
                METHOD.format(ratio=f"{OUTAGE_RATIO:.0%}")
                + "Time reference: "
                + clk_text
                + ". NTP: the GUI server queries the NTP server (SNTP, best of 4) at the start, "
                "every minute and at the end; the offset is added to the GUI server's times. "
                "PTP: the GUI host's clock follows PTP (linuxptp); ptp4l's offset to the "
                "master is the sync quality. "
                + f"Report by TRex GUI {__version__}, generated {fmt_abs(t1 + clk)}."
            ),
            st["muted"],
        )
    )

    def cover(canvas, doc_) -> None:
        pw, ph = A4
        canvas.saveState()
        canvas.setFillColor(colors.HexColor(COVER))
        canvas.rect(0, ph - COVER_BAND, pw, COVER_BAND, stroke=0, fill=1)
        canvas.setFillColor(colors.HexColor(ACCENT))
        canvas.rect(0, ph - COVER_BAND, pw, 2.2 * mm, stroke=0, fill=1)
        x, w = (doc_.leftMargin + 6), doc_.width - 12
        y = ph - 18 * mm
        k = Paragraph("TREX TEST REPORT", st["cover_kicker"])
        _, h = k.wrap(w, 20 * mm)
        k.drawOn(canvas, x, y - h)
        y -= h + 4 * mm
        t = Paragraph(text(rec.title or "Untitled test"), st["cover_title"])
        _, h = t.wrap(w, 30 * mm)
        t.drawOn(canvas, x, y - h)
        y -= h + 4 * mm
        sub = Paragraph(
            text(f"{rec.setup.server_name} · {fmt_abs(t0 + clk)} · {a.duration_s:.0f} s"),
            st["cover_sub"],
        )
        _, h = sub.wrap(w, 20 * mm)
        sub.drawOn(canvas, x, y - h)
        _footer(canvas, doc_)
        canvas.restoreState()

    def later(canvas, doc_) -> None:
        pw, ph = A4
        canvas.saveState()
        canvas.setFillColor(colors.HexColor(ACCENT))
        canvas.rect(0, ph - 3 * mm, pw, 3 * mm, stroke=0, fill=1)
        canvas.setFont(FONT_BOLD, 7)
        canvas.setFillColor(colors.HexColor(INK))
        canvas.drawString((doc_.leftMargin + 6), ph - 11 * mm, "TREX TEST REPORT")
        canvas.setFont(FONT, 7)
        canvas.setFillColor(colors.HexColor(MUTED))
        canvas.drawRightString(pw - doc_.rightMargin - 6, ph - 11 * mm, plain(rec.title)[:90])
        canvas.setStrokeColor(colors.HexColor(GRID))
        canvas.setLineWidth(0.5)
        canvas.line((doc_.leftMargin + 6), ph - 13 * mm, pw - doc_.rightMargin - 6, ph - 13 * mm)
        _footer(canvas, doc_)
        canvas.restoreState()

    def _footer(canvas, doc_) -> None:
        canvas.setFont(FONT, 7)
        canvas.setFillColor(colors.HexColor(MUTED))
        canvas.drawString(
            (doc_.leftMargin + 6),
            9 * mm,
            plain(f"{rec.setup.server_name} · TRex GUI {__version__}")[:110],
        )
        canvas.drawRightString(A4[0] - doc_.rightMargin - 6, 9 * mm, f"Page {doc_.page}")

    doc.multiBuild(out, onFirstPage=cover, onLaterPages=later)
    return buf.getvalue()
