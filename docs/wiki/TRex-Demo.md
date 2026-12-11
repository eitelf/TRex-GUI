# TRex-Demo

This page is for developers and for demonstrations. To install TRex and the GUI for real
tests, refer to [Install TRex](Install-TRex) and [Install the GUI server](Install-GUI-Server).

TRex-Demo is a permanent container for tests and demonstrations on your computer. It
contains these items:

- TRex v3.08 with **4 ports**. The pairs 0↔1 and 2↔3 are connected. Thus you can try port
  groups and run different profiles at the same time.
- The TRex daemon (`trex_daemon_server`).
- The GUI, with the settings for this TRex.

You start and stop TRex in the GUI. Each time, you select **STL** or **ASTF** (D-027). The
container starts again automatically after a crash, a Docker restart or a reboot (D-016).

> **NOTE:** After ASTF traffic, the emulated port link can send old frames again. Thus the
> counters can change when no traffic runs, and old LLDP/CDP neighbors can show again. To
> clear this, stop TRex and start it again in the GUI (D-026).

```sh
python scripts/trex_demo.py up       # the first run builds the images (approximately 10 min), then starts them
python scripts/trex_demo.py status   # health and URLs
python scripts/trex_demo.py logs
python scripts/trex_demo.py down     # stop and remove (the settings and the certificate stay)
```

To use the demo, do these steps:

1. Open **http://127.0.0.1/**. The Server page shows the entry **TRex-Demo (this
   container)**. At first, TRex is stopped.
2. Click **Start ASTF** (the default) or **Start STL**. Under emulation, TRex starts in
   approximately 10 s. Then the GUI connects automatically.
3. Load a profile. The example profiles are in `/opt/trex/stl/`, for example
   `/opt/trex/stl/udp_1pkt_simple.py`.

Put your own profiles in `docker/demo/profiles/`. The GUI shows them as `/profiles/<file>`.

- **Settings:** Copy `docker/demo/.env.example` to `docker/demo/.env`. Change the settings,
  then do `up` again. These are the settings:
  - The bind address. With the default `127.0.0.1`, only this computer has access. With
    `0.0.0.0`, the GUI is available on your network, without a login.
  - The ports.
  - HTTPS with a self-signed certificate.
  - The profile directory.
  - The number of TRex ports (`TREX_DEMO_PORTS=4` or `2`).
- **Start with the computer:** In Docker Desktop, set *Settings → General → Start Docker
  Desktop when you sign in* to on. On ARM64 computers, the `TRex-Demo-binfmt` helper container
  sets up the x86_64 emulation again after each Docker start.
- **Local tools and tests:** They can use the TRex of the demo at `127.0.0.1:4501`. With 4
  ports, the demo is applicable to the port-group tests (`TREX_SERVER4=127.0.0.1:4501:4500`).
  For the tests with 2 ports, set `TREX_DEMO_PORTS=2` or use the test server
  (`scripts/trex_test_server.py`).
- **Host ports:** The demo and the test server use the same host ports. Thus run only one of
  them on port 4501 at a time.
- **New code:** After you get new code, do `python scripts/trex_demo.py rebuild`.
