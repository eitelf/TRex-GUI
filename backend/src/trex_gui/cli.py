"""``trex-gui`` command: start the bridge, serve the built UI on port 80 and optionally HTTPS
on 443 (D-015). Every option can also be set through a ``TREX_GUI_*`` environment variable,
which is how the Linux systemd unit is configured."""

from __future__ import annotations

import argparse
import errno
import os
import socket
import sys
import threading
import webbrowser
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import quote

from . import __version__
from .adapter import FakeAstfAdapter, FakeTrexAdapter, TrexAdapter
from .adapter.daemon import DaemonSettings
from .hostnet import LOCAL_HOSTNET_FILE
from .profiles import default_sources
from .servers import ServerEntryIn
from .service.api import BridgeSettings, create_app, is_loopback
from .tls import TlsError, check_pair, default_data_dir, describe, ensure_self_signed


def _env(name: str, default: str | None = None) -> str | None:
    v = os.environ.get(name)
    return v if v not in (None, "") else default


def _env_bool(name: str) -> bool:
    return (_env(name, "") or "").lower() in ("1", "true", "yes", "on")


def _env_int(name: str, default: int) -> int:
    v = _env(name)
    try:
        return int(v) if v is not None else default
    except ValueError:
        sys.exit(f"{name} must be an integer, got {v!r}")


def default_static_dir() -> Path | None:
    """Built UI: $TREX_GUI_STATIC, a packaged copy, or the repo's frontend/dist."""
    env = _env("TREX_GUI_STATIC")
    candidates = [Path(env)] if env else []
    here = Path(__file__).resolve().parent
    candidates += [here / "static", here.parents[2] / "frontend" / "dist"]
    return next((c for c in candidates if (c / "index.html").is_file()), None)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        prog="trex-gui",
        description="API-first web GUI for Cisco TRex (STL). Options default to TREX_GUI_* "
        "environment variables.",
    )
    p.add_argument(
        "--host",
        default=_env("TREX_GUI_HOST", "0.0.0.0"),
        help="bind address (default 0.0.0.0 = all IPv4 interfaces; '::' for IPv6; "
        "127.0.0.1 = this machine only) [TREX_GUI_HOST]",
    )
    p.add_argument(
        "--port",
        type=int,
        default=_env_int("TREX_GUI_PORT", 80),
        help="HTTP port (default 80; with --https it only redirects; 0 disables HTTP) "
        "[TREX_GUI_PORT]",
    )
    p.add_argument(
        "--https",
        action="store_true",
        default=_env_bool("TREX_GUI_HTTPS"),
        help="serve the GUI over HTTPS [TREX_GUI_HTTPS=1]",
    )
    p.add_argument(
        "--https-port",
        type=int,
        default=_env_int("TREX_GUI_HTTPS_PORT", 443),
        help="HTTPS port (default 443) [TREX_GUI_HTTPS_PORT]",
    )
    p.add_argument(
        "--tls-cert",
        type=Path,
        default=_env("TREX_GUI_TLS_CERT"),
        help="PEM certificate (chain) for HTTPS; implies --https. Without it a self-signed "
        "certificate is generated [TREX_GUI_TLS_CERT]",
    )
    p.add_argument(
        "--tls-key",
        type=Path,
        default=_env("TREX_GUI_TLS_KEY"),
        help="PEM private key [TREX_GUI_TLS_KEY]",
    )
    p.add_argument(
        "--tls-san",
        action="append",
        default=[s.strip() for s in (_env("TREX_GUI_TLS_SAN", "") or "").split(",") if s.strip()],
        help="extra DNS name/IP for the self-signed certificate (repeatable) "
        "[TREX_GUI_TLS_SAN, comma separated]",
    )
    p.add_argument(
        "--data-dir",
        type=Path,
        default=None,
        help="directory for the server database (servers.json) and generated files such as "
        "the self-signed certificate "
        "[TREX_GUI_DATA_DIR, systemd STATE_DIRECTORY]",
    )
    p.add_argument(
        "--token",
        default=_env("TREX_GUI_TOKEN"),
        help="optional API token for scripted clients (the web UI does not send one) "
        "[TREX_GUI_TOKEN]",
    )
    p.add_argument(
        "--seed-server",
        action="append",
        default=[x for x in (_env("TREX_GUI_SEED_SERVERS", "") or "").split(";") if x.strip()],
        help="NAME=HOST[:RPC[:ASYNC]][|daemon=PORT,mode=STL|ASTF,cfg=PATH,cores=N,software] "
        "added to the server database when no entry has that name (repeatable) "
        "[TREX_GUI_SEED_SERVERS, ';' separated]",
    )
    p.add_argument(
        "--demo",
        action="store_true",
        default=_env_bool("TREX_GUI_DEMO"),
        help="simulated TRex, no server needed [TREX_GUI_DEMO=1]",
    )
    p.add_argument(
        "--profile-dir",
        action="append",
        default=[
            d for d in (_env("TREX_GUI_PROFILE_DIRS", "") or "").split(os.pathsep) if d.strip()
        ],
        help="extra folder with your own profiles for the profile library (repeatable) "
        "[TREX_GUI_PROFILE_DIRS, separated by os.pathsep]",
    )
    p.add_argument(
        "--client-path",
        default=_env("TREX_CLIENT_PATH"),
        help="TRex release directory containing the Python client [TREX_CLIENT_PATH]",
    )
    p.add_argument(
        "--stats-interval",
        type=float,
        default=float(_env("TREX_GUI_STATS_INTERVAL", "1") or 1),
        help="seconds between live updates (default 1) [TREX_GUI_STATS_INTERVAL]",
    )
    p.add_argument(
        "--static-dir",
        type=Path,
        default=None,
        help="built UI directory (default: auto-detect) [TREX_GUI_STATIC]",
    )
    p.add_argument(
        "--no-browser",
        action="store_true",
        default=_env_bool("TREX_GUI_NO_BROWSER"),
        help="do not open a browser [TREX_GUI_NO_BROWSER=1]",
    )
    p.add_argument("--version", action="version", version=f"trex-gui {__version__}")
    a = p.parse_args(argv)
    if a.tls_cert or a.tls_key:
        if not (a.tls_cert and a.tls_key):
            p.error("--tls-cert and --tls-key must be given together")
        a.https = True
    if not a.https and a.port == 0:
        p.error("--port 0 disables HTTP, which needs --https")
    return a


def parse_daemon(text: str) -> DaemonSettings:
    """'daemon=8090,mode=STL,cfg=/etc/trex_cfg.yaml,cores=1,software' -> DaemonSettings."""
    values: dict[str, object] = {}
    for part in [p.strip() for p in text.split(",") if p.strip()]:
        key, _, val = part.partition("=")
        key = key.strip()
        if key == "daemon":
            if val:
                values["port"] = int(val)
        elif key == "software":
            values["software"] = val.lower() not in ("0", "false", "no")
        elif key in ("mode", "cfg", "cores", "extra_args"):
            values[key] = val.upper() if key == "mode" else val
        else:
            raise ValueError(f"unknown daemon option {key!r}")
    return DaemonSettings.model_validate(values)


def parse_seed(text: str) -> ServerEntryIn:
    """'Lab A=10.0.0.5:4501:4500' -> server entry (ports optional). With a TRex daemon (#30):
    'Lab A=10.0.0.5|daemon=8090,mode=STL,cfg=/etc/trex_cfg.yaml,cores=1,software'."""
    text, _, daemon_text = text.partition("|")
    daemon = None
    if daemon_text.strip():
        try:
            daemon = parse_daemon(daemon_text)
        except (ValueError, TypeError) as e:
            sys.exit(f"--seed-server daemon part is invalid ({e}): {daemon_text!r}")
    name, sep, addr = text.partition("=")
    if not sep or not name.strip() or not addr.strip():
        sys.exit(f"--seed-server must look like NAME=HOST[:RPC[:ASYNC]], got {text!r}")
    host, *ports = addr.strip().split(":")
    try:
        rpc = int(ports[0]) if ports else 4501
        asyn = int(ports[1]) if len(ports) > 1 else rpc - 1
    except ValueError:
        sys.exit(f"--seed-server ports must be numbers: {text!r}")
    return ServerEntryIn(
        name=name.strip(), host=host, sync_port=rpc, async_port=asyn, daemon=daemon
    )


def build_settings(args: argparse.Namespace) -> BridgeSettings:
    data_dir = args.data_dir or default_data_dir()
    seed = [parse_seed(x) for x in args.seed_server]
    if args.demo and not seed:  # something to click on in demo mode (#18, #8)
        seed = [
            ServerEntryIn(
                name="Demo TRex (simulated)", host="demo.trex.local", daemon=DaemonSettings()
            ),
            ServerEntryIn(name="Demo TRex ASTF (simulated)", host="demo-astf.trex.local"),
        ]
    return BridgeSettings(
        stats_interval=args.stats_interval,
        token=args.token,
        static_dir=args.static_dir or default_static_dir(),
        profile_sources=default_sources(args.client_path, args.profile_dir),
        servers_file=data_dir / ("servers-demo.json" if args.demo else "servers.json"),
        reports_dir=data_dir / ("reports-demo" if args.demo else "reports"),  # (#31)
        timeref_file=data_dir / "timeref.json",  # NTP/PTP reference (#39)
        host_netinfo_file=Path(LOCAL_HOSTNET_FILE),  # DHCP data of this host (#49)
        seed_servers=seed,
    )


def adapter_factory(args: argparse.Namespace) -> Callable[[], TrexAdapter]:
    if args.demo:
        return lambda: FakeTrexAdapter(port_count=4)

    def real() -> TrexAdapter:
        from .adapter.stl import STLAdapter

        return STLAdapter(client_path=args.client_path)

    return real


def daemon_factory(args: argparse.Namespace) -> Callable[[str, DaemonSettings, str], Any]:
    """trex_daemon_server clients (#30): simulated in demo mode, else TRex's own CTRexClient."""
    if args.demo:
        from .adapter.fake import FakeDaemon

        return lambda host, settings, user: FakeDaemon(host, settings, user)
    from .adapter.daemon import OfficialDaemon

    return lambda host, settings, user: OfficialDaemon(host, settings, user, args.client_path)


def mode_factories(args: argparse.Namespace) -> dict[str, Callable[[], TrexAdapter]]:
    """Adapters for servers that run another TRex mode than STL (#8)."""
    if args.demo:
        return {"ASTF": lambda: FakeAstfAdapter(port_count=4)}

    def astf() -> TrexAdapter:
        from .adapter.astf import ASTFAdapter

        return ASTFAdapter(client_path=args.client_path)

    return {"ASTF": astf}


# --- HTTP -> HTTPS redirect -----------------------------------------------------------
def make_redirect_app(https_port: int):
    """Minimal ASGI app for port 80 when HTTPS is on: 308 to the same host/path on HTTPS."""

    async def app(scope, receive, send):  # type: ignore[no-untyped-def]
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
            return
        if scope["type"] != "http":
            return
        headers = dict(scope.get("headers") or [])
        host = headers.get(b"host", b"").decode("latin-1") or "localhost"
        if host.startswith("["):  # [IPv6]:port
            hostname = host[: host.find("]") + 1]
        else:
            hostname = host.rsplit(":", 1)[0] if host.count(":") == 1 else host
        port = "" if https_port == 443 else f":{https_port}"
        path = quote(scope.get("path", "/"), safe="/%:@!$&'()*+,;=-._~")
        qs = scope.get("query_string", b"").decode("latin-1")
        location = f"https://{hostname}{port}{path}{'?' + qs if qs else ''}"
        await send(
            {
                "type": "http.response.start",
                "status": 308,
                "headers": [(b"location", location.encode("latin-1")), (b"content-length", b"0")],
            }
        )
        await send({"type": "http.response.body", "body": b""})

    return app


# --- startup checks -------------------------------------------------------------------
def check_bind(host: str, port: int) -> None:
    """Try the bind before starting so failures come with an actionable message."""
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    s = socket.socket(family, socket.SOCK_STREAM)
    try:
        if sys.platform != "win32":
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind((host, port))
    except PermissionError:
        hint = ""
        if sys.platform.startswith("linux") and port < 1024:
            hint = (
                "\n  Ports below 1024 need root or the CAP_NET_BIND_SERVICE capability on Linux."
                "\n  Use the systemd service (wiki: Install the GUI server; recommended), or"
                "\n  `sudo setcap cap_net_bind_service=+ep $(readlink -f $(which python3))`,"
                "\n  or choose a higher port, e.g. --port 8080."
            )
        elif sys.platform == "win32":
            hint = (
                "\n  On Windows this usually means the port is used by another program or "
                "reserved\n  (check `netsh interface ipv4 show excludedportrange protocol=tcp`); "
                "choose another port with --port/--https-port."
            )
        sys.exit(f"Cannot listen on {host}:{port}: permission denied.{hint}")
    except OSError as e:
        if e.errno in (errno.EADDRINUSE, getattr(errno, "WSAEADDRINUSE", -1)) or getattr(
            e, "winerror", None
        ) in (10048, 10013):
            sys.exit(
                f"Cannot listen on {host}:{port}: the port is already in use (another web "
                "server?). Stop it or choose another port with --port/--https-port."
            )
        sys.exit(f"Cannot listen on {host}:{port}: {e}")
    finally:
        s.close()


def resolve_tls(args: argparse.Namespace) -> tuple[Path, Path, bool]:
    """Return (cert, key, self_signed)."""
    if args.tls_cert:
        check_pair(args.tls_cert, args.tls_key)
        return args.tls_cert, args.tls_key, False
    data_dir = args.data_dir or default_data_dir()
    cert, key = ensure_self_signed(data_dir, args.tls_san)
    return cert, key, True


def _display_host(host: str) -> str:
    if host in ("0.0.0.0", "::", ""):
        return "127.0.0.1"
    return f"[{host}]" if ":" in host else host


def main(argv: list[str] | None = None) -> None:
    import uvicorn

    args = parse_args(argv)
    settings = build_settings(args)
    app = create_app(adapter_factory(args), settings, mode_factories(args), daemon_factory(args))
    shown = _display_host(args.host)

    tls: tuple[Path, Path, bool] | None = None
    if args.https:
        try:
            tls = resolve_tls(args)
        except TlsError as e:
            sys.exit(f"HTTPS setup failed: {e}")
        check_bind(args.host, args.https_port)
    if args.port:
        check_bind(args.host, args.port)

    if settings.static_dir is None:
        print("Note: no built UI found (run `npm run build` in frontend/); serving the API only.")
    if args.https:
        assert tls is not None
        cert, _, self_signed = tls
        port = "" if args.https_port == 443 else f":{args.https_port}"
        url = f"https://{shown}{port}/"
        kind = "self-signed certificate" if self_signed else "certificate"
        print(f"TRex GUI {__version__} on {url}  (API docs: {url}api/docs)")
        print(f"  {kind}: {cert} ({describe(cert)})")
        if self_signed:
            print(
                "  Browsers will warn about the self-signed certificate; accept it once or "
                "use --tls-cert/--tls-key."
            )
        if args.port:
            print(f"  http://{shown}:{args.port}/ redirects to HTTPS")
    else:
        port = "" if args.port == 80 else f":{args.port}"
        url = f"http://{shown}{port}/"
        print(f"TRex GUI {__version__} on {url}  (API docs: {url}api/docs)")
    if not is_loopback(args.host):
        print(f"  Listening on {args.host}: reachable from the network, without login (D-015).")

    if not args.no_browser and settings.static_dir is not None:
        threading.Timer(1.0, webbrowser.open, args=(url,)).start()

    if args.https and args.port:
        # Redirect server in a background thread (uvicorn installs signal handlers only in the
        # main thread, so Ctrl+C/SIGTERM stops the main HTTPS server and the process).
        redirect = uvicorn.Server(
            uvicorn.Config(
                make_redirect_app(args.https_port),
                host=args.host,
                port=args.port,
                lifespan="off",
                log_level="warning",
            )
        )
        threading.Thread(target=redirect.run, name="http-redirect", daemon=True).start()

    if args.https:
        assert tls is not None
        uvicorn.run(
            app,
            host=args.host,
            port=args.https_port,
            ssl_certfile=str(tls[0]),
            ssl_keyfile=str(tls[1]),
            log_level="warning",
        )
    else:
        uvicorn.run(app, host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
