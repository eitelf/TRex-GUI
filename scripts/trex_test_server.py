#!/usr/bin/env python3
"""Manage the Docker-based TRex test server (DECISIONS.md D-009). Works on Linux, macOS and
Windows. Dev/CI tooling only: it drives Docker, never TRex (TRex is controlled via its API).

    python scripts/trex_test_server.py build | start | stop | logs | export-client [DEST]
"""

from __future__ import annotations

import argparse
import platform
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IMAGE = "trex-gui/trex-server:3.08"
CONTAINER = "trex-gui-server"
CONTEXT = ROOT / "docker" / "trex-server"
DEFAULT_CLIENT_DIR = ROOT / ".trex-client"
READY_MARKERS = ("zmq publisher at",)
FAIL_MARKERS = ("Could not find all interfaces", "EAL: Error", "PANIC")


def docker(*args: str, check: bool = True, capture: bool = False) -> subprocess.CompletedProcess:
    if shutil.which("docker") is None:
        sys.exit("docker not found on PATH")
    return subprocess.run(
        ["docker", *args], check=check, text=True, capture_output=capture, encoding="utf-8"
    )


def ensure_amd64_emulation() -> None:
    arch = docker("info", "--format", "{{.Architecture}}", capture=True).stdout.strip()
    if arch in ("x86_64", "amd64"):
        return
    probe = docker(
        "run", "--rm", "--platform", "linux/amd64", "alpine", "true", check=False, capture=True
    )
    if probe.returncode != 0:
        print(f"Docker engine is {arch}: registering x86_64 emulation (tonistiigi/binfmt)")
        docker("run", "--privileged", "--rm", "tonistiigi/binfmt", "--install", "amd64")


def cmd_build(_: argparse.Namespace) -> None:
    ensure_amd64_emulation()
    docker("build", "--platform", "linux/amd64", "-t", IMAGE, str(CONTEXT))


def cmd_start(a: argparse.Namespace) -> None:
    ensure_amd64_emulation()
    docker("rm", "-f", CONTAINER, check=False, capture=True)
    docker(
        "run", "-d", "--name", CONTAINER, "--privileged", "--platform", "linux/amd64",
        "-p", f"{a.bind}:4501:4501", "-p", f"{a.bind}:4500:4500", IMAGE,
        capture=True,
    )  # fmt: skip
    deadline = time.monotonic() + a.timeout
    while time.monotonic() < deadline:
        logs = docker("logs", CONTAINER, check=False, capture=True)
        out = (logs.stdout or "") + (logs.stderr or "")
        if any(m in out for m in FAIL_MARKERS):
            sys.exit(f"TRex failed to start:\n{out[-3000:]}")
        running = docker(
            "inspect", "-f", "{{.State.Running}}", CONTAINER, check=False, capture=True
        ).stdout.strip()
        if running != "true":
            sys.exit(f"TRex container exited:\n{out[-3000:]}")
        if any(m in out for m in READY_MARKERS):
            time.sleep(a.settle)  # RPC server comes up right after the publisher
            print(f"TRex is up on {a.bind}:4501 (RPC) / {a.bind}:4500 (async)")
            return
        time.sleep(1)
    sys.exit(f"TRex did not become ready within {a.timeout}s")


def cmd_stop(_: argparse.Namespace) -> None:
    docker("rm", "-f", CONTAINER, check=False)


def cmd_logs(_: argparse.Namespace) -> None:
    docker("logs", "--tail", "200", CONTAINER, check=False)


def cmd_export_client(a: argparse.Namespace) -> None:
    """Copy the TRex Python client (interactive/, external_libs/) and the example profiles
    (stl/) out of the image."""
    dest = Path(a.dest).resolve()
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    cid = docker("create", "--platform", "linux/amd64", IMAGE, capture=True).stdout.strip()
    try:
        base = "/opt/trex/"
        docker("cp", f"{cid}:{base}automation/trex_control_plane/interactive", str(dest))
        docker("cp", f"{cid}:{base}external_libs", str(dest))
        docker("cp", f"{cid}:{base}stl", str(dest))  # example profiles (#15)
    finally:
        docker("rm", cid, check=False, capture=True)
    print(f"TRex client exported to {dest}\nSet TREX_CLIENT_PATH={dest}")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("build").set_defaults(fn=cmd_build)
    s = sub.add_parser("start")
    s.add_argument("--bind", default="127.0.0.1")
    s.add_argument("--timeout", type=float, default=300)
    s.add_argument(
        "--settle", type=float, default=5 if platform.machine() in ("x86_64", "AMD64") else 15
    )
    s.set_defaults(fn=cmd_start)
    sub.add_parser("stop").set_defaults(fn=cmd_stop)
    sub.add_parser("logs").set_defaults(fn=cmd_logs)
    e = sub.add_parser("export-client")
    e.add_argument("dest", nargs="?", default=str(DEFAULT_CLIENT_DIR))
    e.set_defaults(fn=cmd_export_client)
    a = p.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
