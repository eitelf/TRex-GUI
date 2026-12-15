# TRex-GUI

TRex-GUI is a web GUI for [Cisco TRex](https://github.com/cisco-system-traffic-generator/trex-core).
It controls TRex in Stateless (STL) mode and in Advanced Stateful (ASTF) mode.

The GUI has these functions:

- It keeps a list of TRex servers and connects to one or more of them.
- It acquires and releases ports, and it controls port groups.
- It starts, changes and stops STL and ASTF traffic.
- It shows live telemetry, which includes pg_id latency.
- It shows LLDP/CDP neighbors and an event log.
- It starts and stops TRex with the TRex daemon, and it makes the TRex config for you.
- It records tests and makes PDF reports.
- It compares its clock with an NTP or PTP time reference. It offers the NTP servers from
  DHCP as choices.
- It shows the DHCP addresses of the TRex hosts. It tells if TRex can send with them, and it
  can set a port to such an address.

> **WARNING:** The GUI has no login. Use the GUI only on a trusted lab network (D-015).

## Install and operate

Use these pages to install TRex and the GUI server from the downloads, and to use the GUI.
You do not need a development environment.

1. [Install TRex](Install-TRex): the TRex host, the TRex daemon and the network ports.
2. [Install the GUI server](Install-GUI-Server): the GUI as a systemd service.
3. [First steps](First-Steps): add the TRex server, make the TRex config, start traffic.
4. [User guide](User-Guide): all functions of the GUI.
5. [Troubleshooting](Troubleshooting): known problems and their solutions.

TRex and the GUI server can be on the same host or on different hosts.

```
Browser ──HTTP/HTTPS──► GUI server ──ZMQ 4500/4501──► TRex
                                   └──JSON-RPC 8090──► TRex daemon (starts and stops TRex)
                                                          └─ reads the data of the optional
                                                             helper trex-host-netinfo (DHCP)
```

## Develop and test

Use these pages to change the code of the GUI and to run the tests.

- [Development](Development): the architecture, the backend, the frontend and the rules for
  contributions.
- [Testing](Testing): the unit tests, the TRex test server (Docker), the integration tests,
  the end-to-end tests and the CI jobs.
- [TRex-Demo](TRex-Demo): a container with TRex, the daemon and the GUI on your computer.

## About this documentation

This documentation uses ASD-STE100 Simplified Technical English (D-037). The D-numbers refer
to the decisions in [DECISIONS.md](https://github.com/eitelf/TRex-GUI/blob/main/DECISIONS.md).

The source of these pages is in the directory `docs/wiki` of the repository. A GitHub Actions
job publishes the pages to this wiki after each change on `main` (D-040). Thus, do not edit
the pages in the wiki: the next publication overwrites the changes. Edit `docs/wiki` instead.
