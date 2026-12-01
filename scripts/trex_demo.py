#!/usr/bin/env python3
"""Manage the permanent local TRex-Demo container: TRex v3.08 server + GUI (issue #14,
DECISIONS.md D-016). Works on Linux, macOS and Windows; drives Docker only.

    python scripts/trex_demo.py up        # build if needed, start, wait until healthy
    python scripts/trex_demo.py status    # state, health and URLs
    python scripts/trex_demo.py logs      # last log lines of TRex and the GUI
    python scripts/trex_demo.py restart
    python scripts/trex_demo.py down      # stop and remove the containers (data volume kept)
    python scripts/trex_demo.py rebuild   # rebuild images from the current checkout, restart
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import trex_test_server as tts  # noqa: E402  (same folder: TRex base image build, docker())

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "docker" / "demo"
CONTAINER = "TRex-Demo"
ASTF_CONTAINER = "TRex-Demo-ASTF"  # second TRex, ASTF mode (#8)


def env_value(name: str, default: str) -> str:
    """Read a setting the way docker compose does: process env, then docker/demo/.env."""
    if os.environ.get(name):
        return os.environ[name]
    env_file = DEMO / ".env"
    if env_file.is_file():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            key, sep, value = line.partition("=")
            if sep and key.strip() == name and value.strip():
                return value.strip()
    return default


def compose(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    return tts.docker("compose", "-f", str(DEMO / "compose.yaml"), *args, check=check)


def ensure_base_image(force: bool = False) -> None:
    have = tts.docker("image", "inspect", tts.IMAGE, check=False, capture=True).returncode == 0
    if force or not have:
        print(f"Building TRex base image {tts.IMAGE} (downloads the TRex release)...")
        tts.cmd_build(argparse.Namespace())


def health() -> tuple[str, str]:
    r = tts.docker(
        "inspect",
        "-f",
        "{{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{else}}-{{end}}",
        CONTAINER,
        check=False,
        capture=True,
    )
    if r.returncode != 0:
        return "absent", "-"
    state, _, hs = r.stdout.strip().partition(" ")
    return state, hs


def urls() -> list[str]:
    bind = env_value("TREX_DEMO_BIND", "127.0.0.1")
    host = "127.0.0.1" if bind in ("0.0.0.0", "::") else bind
    http = env_value("TREX_DEMO_HTTP_PORT", "80")
    https = env_value("TREX_DEMO_HTTPS_PORT", "443")
    on = env_value("TREX_DEMO_HTTPS", "0").lower() in ("1", "true", "yes", "on")
    out = [f"https://{host}{'' if https == '443' else ':' + https}/  (self-signed)"] if on else []
    out.append(f"http://{host}{'' if http == '80' else ':' + http}/")
    rpc = env_value("TREX_DEMO_RPC_PORT", "4501")
    out.append(f"TRex RPC for local tools: 127.0.0.1:{rpc} (TREX_SERVER=127.0.0.1)")
    return out


def wait_healthy(timeout: float) -> None:
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        state, hs = health()
        if (state, hs) != last:
            print(f"  {CONTAINER}: {state}, health {hs}")
            last = (state, hs)
        if hs == "healthy":
            return
        if state in ("exited", "dead"):
            tts.docker("logs", "--tail", "60", CONTAINER, check=False)
            sys.exit(f"{CONTAINER} stopped")
        time.sleep(3)
    tts.docker("logs", "--tail", "60", CONTAINER, check=False)
    sys.exit(f"{CONTAINER} did not become healthy within {timeout:.0f}s")


def warn_port_conflicts() -> None:
    r = tts.docker("ps", "--filter", f"name=^{tts.CONTAINER}$", "-q", check=False, capture=True)
    if r.stdout.strip():
        print(
            f"Note: the test server {tts.CONTAINER} is running and also uses 4500/4501; "
            f"stop it first: python scripts/trex_test_server.py stop"
        )


def cmd_up(a: argparse.Namespace) -> None:
    tts.ensure_amd64_emulation()
    ensure_base_image(force=a.rebuild_base)
    warn_port_conflicts()
    compose("up", "-d", "--build")
    print("Waiting for TRex and the GUI (about 1 minute under x86 emulation)...")
    wait_healthy(a.timeout)
    cmd_status(a)


def cmd_rebuild(a: argparse.Namespace) -> None:
    a.rebuild_base = getattr(a, "rebuild_base", False)
    cmd_up(a)


def cmd_status(_: argparse.Namespace) -> None:
    state, hs = health()
    print(f"{CONTAINER}: {state}, health {hs}")
    if state == "running":
        print("Open:")
        for u in urls():
            print(f"  {u}")
        print(
            "Profiles: /opt/trex/stl/*.py and /opt/trex/astf/*.py (TRex examples), /profiles/ "
            f"(your folder {env_value('TREX_DEMO_PROFILES', './profiles')} in docker/demo)"
        )
    astf = tts.docker(
        "inspect", "-f", "{{.State.Status}}", ASTF_CONTAINER, check=False, capture=True
    ).stdout.strip()
    print(f"{ASTF_CONTAINER} (TRex in ASTF mode, #8): {astf or 'not created'}")


def cmd_logs(a: argparse.Namespace) -> None:
    tts.docker("logs", "--tail", str(a.tail), CONTAINER, check=False)


def cmd_restart(a: argparse.Namespace) -> None:
    tts.ensure_amd64_emulation()
    compose("restart")
    wait_healthy(a.timeout)
    cmd_status(a)


def cmd_down(_: argparse.Namespace) -> None:
    compose("down")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    for name, fn in (("up", cmd_up), ("rebuild", cmd_rebuild), ("restart", cmd_restart)):
        s = sub.add_parser(name)
        s.add_argument("--timeout", type=float, default=600)
        if name != "restart":
            s.add_argument(
                "--rebuild-base",
                action="store_true",
                help="also rebuild the TRex base image (re-downloads the release)",
            )
        s.set_defaults(fn=fn)
    sub.add_parser("status").set_defaults(fn=cmd_status)
    lg = sub.add_parser("logs")
    lg.add_argument("--tail", type=int, default=100)
    lg.set_defaults(fn=cmd_logs)
    sub.add_parser("down").set_defaults(fn=cmd_down)
    a = p.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
