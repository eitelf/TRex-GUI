"""Contract test: the hand-written TS types in frontend/src/api/types.ts must have the same
fields as the bridge's OpenAPI schemas, so UI and API cannot drift apart silently."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from trex_gui.adapter import FakeTrexAdapter
from trex_gui.service.api import create_app

TYPES_TS = Path(__file__).resolve().parents[2] / "frontend" / "src" / "api" / "types.ts"

# TS interface -> OpenAPI component schema
PAIRS = {
    "ServerEntryIn": "ServerEntryIn",
    "ServerState": "ServerState",
    "ServerInfo": "ServerInfo",
    "PortGroup": "PortGroup",
    "PortSettings": "PortSettings",
    "NeighborInfo": "NeighborInfo",
    "PortInfo": "PortInfo",
    "ProfileRequest": "ProfileRequest",
    "StartRequest": "StartRequest",
    "PortStats": "PortStats",
    "StatsSnapshot": "StatsSnapshot",
    "TrexEvent": "Event",
    "FlowStats": "FlowStats",
    "LatencyStats": "LatencyStats",
    "PgidStats": "PgidStats",
    "Tunable": "Tunable",
    "ProfileInfo": "ProfileInfo",
    "ProfileSource": "ProfileSource",
    "ProfileCatalog": "ProfileCatalog",
    "ImportResult": "ImportResult",  # (#35)
    "TimeRefSettings": "TimeRefSettings",  # (#39)
    "TimeRefStatus": "TimeRefStatus",
    "TimeRefInfo": "TimeRefInfo",
    "DaemonSettings": "DaemonSettings",  # (#30, #41)
    "DaemonStatus": "DaemonStatus",
    "TrexConfig": "TrexConfig",  # (#41)
    "TrexPortInfo": "TrexPortInfo",
    "TrexPlatform": "TrexPlatform",
    "TrexDualIf": "TrexDualIf",
    "TrexConfigCheck": "TrexConfigCheck",
    "HostTrexConfig": "HostTrexConfig",
    "NicInfo": "NicInfo",
    "HostIpv4": "HostIpv4",  # (#49, #50)
    "HostDhcp": "HostDhcp",
    "HostInterface": "HostInterface",
    "HostNetwork": "HostNetwork",
    "PortHostIp": "PortHostIp",
    "HostNetworkView": "HostNetworkView",
    "DhcpNtpServer": "DhcpNtpServer",
}


def ts_interfaces(text: str) -> dict[str, set[str]]:
    out = {}
    for name, body in re.findall(r"export interface (\w+) \{(.*?)\n\}", text, re.S):
        out[name] = set(re.findall(r"^\s*(\w+)\??:", body, re.M))
    return out


@pytest.fixture(scope="module")
def schemas() -> dict[str, dict]:
    app = create_app(FakeTrexAdapter)
    return app.openapi()["components"]["schemas"]


@pytest.mark.skipif(not TYPES_TS.is_file(), reason="frontend sources not present")
@pytest.mark.parametrize(("ts_name", "schema_name"), PAIRS.items())
def test_ts_types_match_openapi(ts_name, schema_name, schemas):
    ts = ts_interfaces(TYPES_TS.read_text(encoding="utf-8"))
    assert ts_name in ts, f"interface {ts_name} missing in types.ts"
    api_fields = set(schemas[schema_name]["properties"])
    assert ts[ts_name] == api_fields, (
        f"{ts_name} drifted: only in TS {sorted(ts[ts_name] - api_fields)}, "
        f"only in API {sorted(api_fields - ts[ts_name])}"
    )


def test_error_codes_known_to_ui():
    from trex_gui.adapter import errors

    codes = {
        c.code
        for c in vars(errors).values()
        if isinstance(c, type) and issubclass(c, errors.TrexGuiError)
    }
    text = TYPES_TS.read_text(encoding="utf-8")
    missing = [c for c in codes if f'"{c}"' not in text]
    assert not missing, f"ErrorCode union in types.ts lacks {missing}"
