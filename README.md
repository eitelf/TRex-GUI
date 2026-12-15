# TRex-GUI

TRex-GUI is a web GUI for [Cisco TRex](https://github.com/cisco-system-traffic-generator/trex-core).
It controls TRex in Stateless (STL) mode and in Advanced Stateful (ASTF) mode.

> **Status:** The project is in development. For the current work, refer to the
> [issues](https://github.com/eitelf/TRex-GUI/issues).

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

## Documentation

The documentation is in the **[wiki](https://github.com/eitelf/TRex-GUI/wiki)**. It has two
parts.

**Install and operate:** to install TRex and the GUI server from the downloads, and to use the
GUI.

1. [Install TRex](https://github.com/eitelf/TRex-GUI/wiki/Install-TRex)
2. [Install the GUI server](https://github.com/eitelf/TRex-GUI/wiki/Install-GUI-Server)
3. [First steps](https://github.com/eitelf/TRex-GUI/wiki/First-Steps)
4. [User guide](https://github.com/eitelf/TRex-GUI/wiki/User-Guide)
5. [Troubleshooting](https://github.com/eitelf/TRex-GUI/wiki/Troubleshooting)

**Develop and test:** to change the code and to run the tests.

- [Development](https://github.com/eitelf/TRex-GUI/wiki/Development)
- [Testing](https://github.com/eitelf/TRex-GUI/wiki/Testing)
- [TRex-Demo](https://github.com/eitelf/TRex-GUI/wiki/TRex-Demo)

The source of the wiki is in [docs/wiki](docs/wiki). A GitHub Actions job publishes it to the
wiki after each change on `main` (D-040). [DECISIONS.md](DECISIONS.md) records the decisions.
[PREFERENCES.md](PREFERENCES.md) records the preferences.

This documentation uses ASD-STE100 Simplified Technical English (D-037).

## License

MIT. TRex is a separate project with its own license.
