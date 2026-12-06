"""Recordings in progress and finished reports (#31).

One recording per server at a time. Finished reports are kept in the data directory as
``<id>.json`` (the recording, so a report can be rendered again), ``<id>.pdf`` and
``<id>.info.json`` (the list entry). ``folder=None`` keeps everything in memory (tests).
"""

from __future__ import annotations

import logging
import os
import threading
import time
import uuid
from pathlib import Path

from ..adapter.errors import InvalidStateError, TrexGuiError
from ..adapter.models import Event
from ..timeref import TimeRefStatus
from .analysis import analyze
from .model import RecordedAction, Recording, RecordingStatus, ReportInfo, Sample, Setup
from .pdf import render

log = logging.getLogger("trex_gui.reports")

MAX_SAMPLES = 24 * 3600  # one day at 1 Hz; then the recording stops by itself


class ReportNotFoundError(TrexGuiError):
    code = "report_not_found"


def _status(r: Recording) -> RecordingStatus:
    return RecordingStatus(
        id=r.id,
        server_id=r.server_id,
        title=r.title,
        started_at=r.started_at,
        samples=len(r.samples),
        events=len(r.events),
        actions=len(r.actions),
    )


def _info(r: Recording, pdf: bool) -> ReportInfo:
    a = analyze(r)
    return ReportInfo(
        id=r.id,
        server_id=r.server_id,
        server_name=r.setup.server_name,
        title=r.title,
        note=r.note,
        mode=r.setup.info.mode if r.setup.info else None,
        started_at=r.started_at,
        stopped_at=r.stopped_at or r.started_at,
        duration_s=a.duration_s,
        total_lost=a.total_lost,
        outages=sum(len(d.outages) for d in a.directions),
        longest_convergence_ms=a.longest_convergence_ms,
        max_latency_us=a.max_latency_us,
        total_errors=a.total_errors,
        has_pdf=pdf,
    )


class ReportStore:
    def __init__(self, folder: Path | None) -> None:
        self.folder = folder
        self._lock = threading.Lock()
        self._active: dict[str, Recording] = {}
        self._mem: dict[str, tuple[Recording, ReportInfo, bytes]] = {}

    # --- recording --------------------------------------------------------------------
    def start(self, server_id: str, setup: Setup, title: str, note: str = "") -> RecordingStatus:
        with self._lock:
            if server_id in self._active:
                raise InvalidStateError("a recording is already running on this server")
            rec = Recording(
                id=uuid.uuid4().hex[:12],
                server_id=server_id,
                title=title.strip() or f"{setup.server_name} test",
                note=note.strip(),
                started_at=time.time(),
                setup=setup,
            )
            self._active[server_id] = rec
            return _status(rec)

    def active(self, server_id: str) -> RecordingStatus | None:
        r = self._active.get(server_id)
        return _status(r) if r else None

    def recording_servers(self) -> list[str]:
        return list(self._active)

    def add_sample(self, server_id: str, sample: Sample) -> bool:
        """False when the recording just reached MAX_SAMPLES (the caller stops it)."""
        r = self._active.get(server_id)
        if r is None:
            return True
        r.samples.append(sample)
        return len(r.samples) < MAX_SAMPLES

    def add_events(self, events: list[Event]) -> None:
        for e in events:
            r = self._active.get(e.server or "")
            if r is not None and e.timestamp >= r.started_at:
                r.events.append(e)

    def add_timeref(self, status: TimeRefStatus, server_id: str | None = None) -> None:
        """A time reference measurement for one recording, or all running ones (#39)."""
        for sid, r in list(self._active.items()):
            if server_id is None or sid == server_id:
                r.timeref.append(status)

    def add_action(self, server_id: str, text: str, **details: object) -> None:
        r = self._active.get(server_id)
        if r is not None:
            r.actions.append(RecordedAction(t=time.time(), text=text, details=details))

    def stop(self, server_id: str) -> ReportInfo:
        """End the recording, analyse it, render and keep the PDF. Slow: run in a thread."""
        with self._lock:
            r = self._active.pop(server_id, None)
        if r is None:
            raise InvalidStateError("no recording is running on this server")
        r.stopped_at = max([time.time()] + [x.t for x in r.samples[-1:]])
        pdf = render(r, analyze(r))
        info = _info(r, pdf=True)
        self._save(r, info, pdf)
        return info

    # --- finished reports ---------------------------------------------------------------
    def _save(self, r: Recording, info: ReportInfo, pdf: bytes) -> None:
        if self.folder is None:
            self._mem[r.id] = (r, info, pdf)
            return
        self.folder.mkdir(parents=True, exist_ok=True)
        for name, data in (
            (f"{r.id}.json", r.model_dump_json().encode()),
            (f"{r.id}.pdf", pdf),
            (f"{r.id}.info.json", info.model_dump_json().encode()),
        ):
            tmp = self.folder / (name + ".tmp")
            tmp.write_bytes(data)
            os.replace(tmp, self.folder / name)

    def list(self) -> list[ReportInfo]:
        if self.folder is None:
            infos = [i for _, i, _ in self._mem.values()]
        else:
            infos = []
            for f in self.folder.glob("*.info.json") if self.folder.is_dir() else []:
                try:
                    infos.append(ReportInfo.model_validate_json(f.read_text(encoding="utf-8")))
                except (OSError, ValueError) as e:
                    log.warning("skipping unreadable report %s: %s", f.name, e)
        return sorted(infos, key=lambda i: i.started_at, reverse=True)

    def _check_id(self, report_id: str) -> None:
        if not report_id.isalnum():
            raise ReportNotFoundError(f"no report {report_id!r}")

    def info(self, report_id: str) -> ReportInfo:
        self._check_id(report_id)
        for i in self.list():
            if i.id == report_id:
                return i
        raise ReportNotFoundError(f"no report {report_id!r}")

    def recording(self, report_id: str) -> Recording:
        self._check_id(report_id)
        if self.folder is None:
            if report_id not in self._mem:
                raise ReportNotFoundError(f"no report {report_id!r}")
            return self._mem[report_id][0]
        f = self.folder / f"{report_id}.json"
        if not f.is_file():
            raise ReportNotFoundError(f"no report {report_id!r}")
        return Recording.model_validate_json(f.read_text(encoding="utf-8"))

    def pdf(self, report_id: str) -> bytes:
        self._check_id(report_id)
        if self.folder is None:
            if report_id not in self._mem:
                raise ReportNotFoundError(f"no report {report_id!r}")
            return self._mem[report_id][2]
        f = self.folder / f"{report_id}.pdf"
        if not f.is_file():
            raise ReportNotFoundError(f"no report {report_id!r}")
        return f.read_bytes()

    def delete(self, report_id: str) -> None:
        self._check_id(report_id)
        if self.folder is None:
            if self._mem.pop(report_id, None) is None:
                raise ReportNotFoundError(f"no report {report_id!r}")
            return
        found = False
        for suffix in (".json", ".pdf", ".info.json"):
            f = self.folder / f"{report_id}{suffix}"
            if f.exists():
                f.unlink()
                found = True
        if not found:
            raise ReportNotFoundError(f"no report {report_id!r}")
