#!/usr/bin/env python3
"""Download the official TRex release and extract only what the GUI needs: the Python
client (automation/trex_control_plane/interactive), its vendored libs (external_libs) and the
example profiles (stl/, astf/ and the avl/ and cap2/ pcaps ASTF profiles use). About 65 MB
extracted from the ~270 MB release. Downloads resume after dropped connections; the tarball
is deleted afterwards.

    python scripts/fetch_trex_client.py                 # -> ./trex-release/v3.08
    python scripts/fetch_trex_client.py --dest C:/trex --version v3.08
    then: TREX_CLIENT_PATH=<dest>/<version>

Not a TRex control path: it only downloads files (D-001).
"""

from __future__ import annotations

import argparse
import sys
import tarfile
import time
import urllib.request
from pathlib import Path

BASE_URL = "https://trex-tgn.cisco.com/trex/release"
DEFAULT_VERSION = "v3.08"
PARTS = (
    "automation/trex_control_plane/interactive/",
    "automation/trex_control_plane/stf/",  # CTRexClient for trex_daemon_server (#30)
    "external_libs/",
    "stl/",
    "astf/",
    "avl/",
    "cap2/",
)


class _Progress:
    def __init__(self, raw, total: int | None) -> None:
        self.raw, self.total, self.done, self.last = raw, total, 0, 0.0

    def read(self, n: int = -1) -> bytes:
        data = self.raw.read(n)
        self.done += len(data)
        now = time.monotonic()
        if now - self.last > 2 or not data:
            self.last = now
            pct = f" ({100 * self.done / self.total:.0f}%)" if self.total else ""
            print(f"  {self.done / 1e6:.0f} MB{pct}", file=sys.stderr, flush=True)
        return data


def wanted(name: str, version: str) -> bool:
    prefix = f"{version}/"
    return name.startswith(prefix) and name[len(prefix) :].startswith(PARTS)


def download(url: str, target: Path, attempts: int = 8) -> None:
    """Download with retries and HTTP range resume (the release server is slow and may drop
    long transfers)."""
    target.parent.mkdir(parents=True, exist_ok=True)
    total = None
    for attempt in range(1, attempts + 1):
        have = target.stat().st_size if target.exists() else 0
        if total is not None and have >= total:
            return
        headers = {"User-Agent": "trex-gui-fetch/1"}
        if have:
            headers["Range"] = f"bytes={have}-"
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=60) as resp:
                if have and resp.status != 206:  # server ignored Range: start over
                    have = 0
                length = int(resp.headers.get("Content-Length") or 0)
                total = have + length if length else total
                prog = _Progress(resp, total)
                prog.done = have
                with open(target, "ab" if have else "wb") as f:
                    while chunk := prog.read(1 << 20):
                        f.write(chunk)
            if total is None or target.stat().st_size >= total:
                return
        except OSError as e:  # URLError, timeouts, resets
            print(f"  attempt {attempt}: {e}", file=sys.stderr)
        time.sleep(min(30, 2 * attempt))
    sys.exit(f"download failed after {attempts} attempts: {url}")


def is_complete(root: Path) -> bool:
    return (root / "automation/trex_control_plane/interactive/trex/stl/api.py").is_file() and all(
        (root / d).is_dir() for d in ("stl", "astf", "avl")
    )


def fetch(
    version: str, dest: Path, url: str | None = None, keep: bool = False, force: bool = False
) -> Path:
    url = url or f"{BASE_URL}/{version}.tar.gz"
    root = dest / version
    if is_complete(root) and not force:
        print(f"TRex {version} client already present: {root.resolve()} (--force to refetch)")
        return root
    dest.mkdir(parents=True, exist_ok=True)
    tarball = dest / f".{version}.tar.gz.part"
    print(f"Downloading {url} ...", file=sys.stderr)
    download(url, tarball)
    count = 0
    with tarfile.open(tarball, mode="r:gz") as tar:
        for member in tar:
            if not wanted(member.name, version) or not (member.isfile() or member.isdir()):
                continue
            if hasattr(tarfile, "data_filter"):
                tar.extract(member, dest, filter="data")
            else:  # Python without extraction filters: refuse unsafe names ourselves
                if member.name.startswith("/") or ".." in Path(member.name).parts:
                    continue
                tar.extract(member, dest)
            count += 1
    if not keep:
        tarball.unlink()
    if not is_complete(root):
        sys.exit(f"download incomplete: no TRex client under {root}")
    print(f"Extracted {count} entries to {root}")
    print(f"Set TREX_CLIENT_PATH={root.resolve()}")
    return root


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("--version", default=DEFAULT_VERSION)
    p.add_argument("--dest", type=Path, default=Path("trex-release"))
    p.add_argument("--url", help="override the download URL (mirror)")
    p.add_argument("--keep", action="store_true", help="keep the downloaded tarball")
    p.add_argument("--force", action="store_true", help="download even if already present")
    a = p.parse_args()
    fetch(a.version, a.dest, a.url, a.keep, a.force)


if __name__ == "__main__":
    main()
