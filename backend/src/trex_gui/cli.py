"""``trex-gui`` command: start the local bridge, serve the built UI and open the browser."""

from __future__ import annotations

import argparse
import os
import secrets
import sys
import threading
import webbrowser
from pathlib import Path

from . import __version__
from .adapter import FakeTrexAdapter, TrexAdapter
from .service.api import BridgeSettings, create_app, is_loopback

DEFAULT_PORT = 8765


def default_static_dir() -> Path | None:
    """Built UI: packaged copy first, then the repo's frontend/dist (development checkout)."""
    env = os.environ.get("TREX_GUI_STATIC")
    candidates = [Path(env)] if env else []
    here = Path(__file__).resolve().parent
    candidates += [here / "static", here.parents[2] / "frontend" / "dist"]
    return next((c for c in candidates if (c / "index.html").is_file()), None)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="trex-gui", description="API-first GUI for Cisco TRex (STL)")
    p.add_argument("--host", default="127.0.0.1", help="bind address (default: 127.0.0.1)")
    p.add_argument("--port", type=int, default=DEFAULT_PORT)
    p.add_argument(
        "--allow-remote",
        action="store_true",
        help="allow binding to a non-loopback address; requires a token (D-007)",
    )
    p.add_argument("--token", default=os.environ.get("TREX_GUI_TOKEN"), help="API token")
    p.add_argument("--demo", action="store_true", help="use the simulated TRex (no server needed)")
    p.add_argument("--client-path", help="TRex release/client directory (or $TREX_CLIENT_PATH)")
    p.add_argument("--stats-interval", type=float, default=1.0, help="seconds (default 1)")
    p.add_argument("--static-dir", type=Path, help="built UI directory (default: auto-detect)")
    p.add_argument("--no-browser", action="store_true")
    p.add_argument("--version", action="version", version=f"trex-gui {__version__}")
    return p.parse_args(argv)


def build_settings(args: argparse.Namespace) -> BridgeSettings:
    token = args.token
    if not is_loopback(args.host):
        if not args.allow_remote:
            sys.exit(f"refusing to bind to {args.host}: pass --allow-remote to expose the bridge")
        if not token:
            token = secrets.token_urlsafe(24)
            print(f"Generated API token (send as 'Authorization: Bearer <token>'): {token}")
    return BridgeSettings(
        stats_interval=args.stats_interval,
        token=token,
        static_dir=args.static_dir or default_static_dir(),
    )


def adapter_factory(args: argparse.Namespace):  # -> Callable[[], TrexAdapter]
    if args.demo:
        return lambda: FakeTrexAdapter(port_count=4)

    def real() -> TrexAdapter:
        from .adapter.stl import STLAdapter

        return STLAdapter(client_path=args.client_path)

    return real


def main(argv: list[str] | None = None) -> None:
    import uvicorn

    args = parse_args(argv)
    settings = build_settings(args)
    app = create_app(adapter_factory(args), settings)
    url = f"http://{'127.0.0.1' if args.host in ('0.0.0.0', '::') else args.host}:{args.port}/"
    if settings.static_dir is None:
        print("Note: no built UI found (run `npm run build` in frontend/); serving the API only.")
    print(f"TRex GUI {__version__} on {url}  (API docs: {url}api/docs)")
    if not args.no_browser and settings.static_dir is not None:
        threading.Timer(1.0, webbrowser.open, args=(url,)).start()
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
