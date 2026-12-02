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
# trex_daemon_server (#30): logs the TRex version just before it serves on 8090
DAEMON_READY_MARKERS = ("Version :",)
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
    docker("rm", "-f", a.name, check=False, capture=True)
    docker(
        "run", "-d", "--name", a.name, "--privileged", "--platform", "linux/amd64",
        "-e", f"TREX_PORTS={a.ports}",
        "-p", f"{a.bind}:{a.rpc_port}:4501", "-p", f"{a.bind}:{a.async_port}:4500",
        *(["-p", f"{a.bind}:{a.daemon_port}:8090"] if a.daemon else []),
        IMAGE,
        *(["daemon"] if a.daemon else ["--astf"] if a.mode == "astf" else []),
        capture=True,
    )  # fmt: skip
    deadline = time.monotonic() + a.timeout
    while time.monotonic() < deadline:
        logs = docker("logs", a.name, check=False, capture=True)
        out = (logs.stdout or "") + (logs.stderr or "")
        if any(m in out for m in FAIL_MARKERS):
            sys.exit(f"TRex failed to start:\n{out[-3000:]}")
        running = docker(
            "inspect", "-f", "{{.State.Running}}", a.name, check=False, capture=True
        ).stdout.strip()
        if running != "true":
            sys.exit(f"TRex container exited:\n{out[-3000:]}")
        if any(m in out for m in (DAEMON_READY_MARKERS if a.daemon else READY_MARKERS)):
            time.sleep(a.settle)  # RPC server comes up right after the publisher
            if a.daemon:
                print(
                    f"TRex daemon {a.name} is up on {a.bind}:{a.daemon_port}; TRex (stopped) "
                    f"will use {a.bind}:{a.rpc_port} (RPC) / {a.bind}:{a.async_port} (async)"
                )
            else:
                print(
                    f"TRex {a.name} is up on {a.bind}:{a.rpc_port} (RPC) / "
                    f"{a.bind}:{a.async_port} (async)"
                )
            return
        time.sleep(1)
    sys.exit(f"TRex did not become ready within {a.timeout}s")


def cmd_stop(a: argparse.Namespace) -> None:
    docker("rm", "-f", a.name, check=False)


def cmd_logs(a: argparse.Namespace) -> None:
    docker("logs", "--tail", "200", a.name, check=False)


def cmd_export_client(a: argparse.Namespace) -> None:
    """Copy the TRex Python client (interactive/, external_libs/) and the example profiles
    (stl/, astf/ plus the avl/ and cap2/ pcaps that ASTF profiles read) out of the image."""
    dest = Path(a.dest).resolve()
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    cid = docker("create", "--platform", "linux/amd64", IMAGE, capture=True).stdout.strip()
    try:
        base = "/opt/trex/"
        docker("cp", f"{cid}:{base}automation/trex_control_plane/interactive", str(dest))
        docker("cp", f"{cid}:{base}external_libs", str(dest))
        for part in ("stl", "astf", "avl", "cap2"):  # example profiles (#15, #8)
            docker("cp", f"{cid}:{base}{part}", str(dest))
        # the daemon client (CTRexClient) for start/stop (#30)
        docker("cp", f"{cid}:{base}automation/trex_control_plane/stf", str(dest))
    finally:
        docker("rm", cid, check=False, capture=True)
    print(f"TRex client exported to {dest}\nSet TREX_CLIENT_PATH={dest}")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("build").set_defaults(fn=cmd_build)
    s = sub.add_parser("start", help="start a TRex container (a second one: --name/--rpc-port)")
    s.add_argument("--name", default=CONTAINER, help="container name (default %(default)s)")
    s.add_argument("--rpc-port", type=int, default=4501, help="host port for RPC 4501")
    s.add_argument("--async-port", type=int, default=4500, help="host port for async 4500")
    s.add_argument("--ports", type=int, choices=(2, 4), default=2, help="2 or 4 ports (pairs)")
    s.add_argument(
        "--mode", choices=("stl", "astf"), default="stl", help="TRex mode (default %(default)s)"
    )
    s.add_argument(
        "--daemon",
        action="store_true",
        help="run trex_daemon_server instead of TRex: the GUI starts/stops TRex (#30)",
    )
    s.add_argument("--daemon-port", type=int, default=8090, help="host port for the daemon")
    s.add_argument("--bind", default="127.0.0.1")
    s.add_argument("--timeout", type=float, default=300)
    s.add_argument(
        "--settle", type=float, default=5 if platform.machine() in ("x86_64", "AMD64") else 15
    )
    s.set_defaults(fn=cmd_start)
    for name, fn in (("stop", cmd_stop), ("logs", cmd_logs)):
        x = sub.add_parser(name)
        x.add_argument("--name", default=CONTAINER)
        x.set_defaults(fn=fn)
    e = sub.add_parser("export-client")
    e.add_argument("dest", nargs="?", default=str(DEFAULT_CLIENT_DIR))
    e.set_defaults(fn=cmd_export_client)
    a = p.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
