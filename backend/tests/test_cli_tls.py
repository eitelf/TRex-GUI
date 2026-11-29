"""CLI defaults (port 80, optional HTTPS 443), env configuration, redirect, bind checks and
self-signed/custom certificates. Refs #13, D-015."""

from __future__ import annotations

import datetime as dt
import ipaddress
import os
import socket
import ssl
import sys

import pytest
from cryptography import x509
from fastapi.testclient import TestClient

from trex_gui import cli, tls


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith("TREX_GUI_") or k in ("STATE_DIRECTORY", "TREX_CLIENT_PATH"):
            monkeypatch.delenv(k, raising=False)


# --- options --------------------------------------------------------------------------
def test_defaults_listen_on_all_interfaces_port_80_http():
    a = cli.parse_args([])
    assert (a.host, a.port, a.https, a.https_port) == ("0.0.0.0", 80, False, 443)
    assert a.token is None


def test_env_configuration(monkeypatch, tmp_path):
    monkeypatch.setenv("TREX_GUI_HOST", "127.0.0.1")
    monkeypatch.setenv("TREX_GUI_PORT", "8080")
    monkeypatch.setenv("TREX_GUI_HTTPS", "true")
    monkeypatch.setenv("TREX_GUI_HTTPS_PORT", "8443")
    monkeypatch.setenv("TREX_GUI_TLS_SAN", "lab-gui.example, 10.1.2.3")
    monkeypatch.setenv("TREX_GUI_DEMO", "1")
    monkeypatch.setenv("TREX_CLIENT_PATH", str(tmp_path))
    a = cli.parse_args([])
    assert (a.host, a.port, a.https, a.https_port, a.demo) == ("127.0.0.1", 8080, True, 8443, True)
    assert a.tls_san == ["lab-gui.example", "10.1.2.3"]
    assert a.client_path == str(tmp_path)
    assert cli.parse_args(["--port", "9000"]).port == 9000  # CLI beats env


def test_tls_cert_implies_https_and_needs_key(tmp_path):
    a = cli.parse_args(["--tls-cert", "c.pem", "--tls-key", "k.pem"])
    assert a.https
    with pytest.raises(SystemExit):
        cli.parse_args(["--tls-cert", "c.pem"])
    with pytest.raises(SystemExit):
        cli.parse_args(["--port", "0"])  # no HTTP and no HTTPS


def test_bad_env_int(monkeypatch):
    monkeypatch.setenv("TREX_GUI_PORT", "eighty")
    with pytest.raises(SystemExit, match="TREX_GUI_PORT"):
        cli.parse_args([])


# --- redirect -------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("https_port", "host", "url", "location"),
    [
        (443, "lab-gui", "/api/ports?x=1", "https://lab-gui/api/ports?x=1"),
        (443, "lab-gui:80", "/", "https://lab-gui/"),
        (8443, "10.0.0.5:8080", "/a/b", "https://10.0.0.5:8443/a/b"),
        (443, "[::1]:80", "/", "https://[::1]/"),
    ],
)
def test_http_redirects_to_https(https_port, host, url, location):
    c = TestClient(cli.make_redirect_app(https_port))
    r = c.get(url, headers={"host": host}, follow_redirects=False)
    assert r.status_code == 308
    assert r.headers["location"] == location


# --- bind check -----------------------------------------------------------------------
def test_check_bind_ok_on_free_port():
    cli.check_bind("127.0.0.1", 0)


def test_check_bind_port_in_use():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen()
    try:
        with pytest.raises(SystemExit, match="already in use|permission denied"):
            cli.check_bind("127.0.0.1", s.getsockname()[1])
    finally:
        s.close()


def test_check_bind_privileged_hint(monkeypatch):
    class Sock:
        def __init__(self, *a):
            pass

        def setsockopt(self, *a):
            pass

        def bind(self, addr):
            raise PermissionError(13, "Permission denied")

        def close(self):
            pass

    monkeypatch.setattr(cli.socket, "socket", Sock)
    monkeypatch.setattr(sys, "platform", "linux")
    with pytest.raises(SystemExit) as e:
        cli.check_bind("0.0.0.0", 80)
    msg = str(e.value)
    assert "CAP_NET_BIND_SERVICE" in msg and "systemd" in msg and "--port 8080" in msg


# --- certificates ---------------------------------------------------------------------
def test_self_signed_generated_once_with_sans(tmp_path):
    cert, key = tls.ensure_self_signed(tmp_path, ["lab-gui.example", "10.1.2.3"])
    c = x509.load_pem_x509_certificate(cert.read_bytes())
    san = c.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    dns = san.get_values_for_type(x509.DNSName)
    ips = san.get_values_for_type(x509.IPAddress)
    assert {"localhost", "lab-gui.example", socket.gethostname()} <= set(dns)
    assert {ipaddress.ip_address("127.0.0.1"), ipaddress.ip_address("::1")} <= set(ips)
    assert ipaddress.ip_address("10.1.2.3") in ips
    assert c.not_valid_after_utc - dt.datetime.now(dt.timezone.utc) > dt.timedelta(days=1000)
    # usable by the TLS stack
    ssl.create_default_context(ssl.Purpose.CLIENT_AUTH).load_cert_chain(cert, key)
    if sys.platform != "win32":
        assert (key.stat().st_mode & 0o777) == 0o600
    # reused on the next start
    before = cert.read_bytes()
    assert tls.ensure_self_signed(tmp_path)[0].read_bytes() == before


def test_self_signed_renewed_when_expiring(tmp_path, monkeypatch):
    cert, _ = tls.ensure_self_signed(tmp_path)
    before = cert.read_bytes()
    monkeypatch.setattr(tls, "RENEW_BEFORE_DAYS", 10 * 365)  # pretend it is about to expire
    assert tls.ensure_self_signed(tmp_path)[0].read_bytes() != before


def test_custom_pair_validated(tmp_path):
    cert, key = tls.ensure_self_signed(tmp_path / "a")
    other_cert, _ = tls.ensure_self_signed(tmp_path / "b")
    tls.check_pair(cert, key)
    with pytest.raises(tls.TlsError, match="not found"):
        tls.check_pair(tmp_path / "missing.pem", key)
    with pytest.raises(tls.TlsError, match="cannot use"):
        tls.check_pair(other_cert, key)  # key does not match certificate


def test_resolve_tls_prefers_custom_then_data_dir(tmp_path, monkeypatch):
    cert, key = tls.ensure_self_signed(tmp_path / "custom")
    a = cli.parse_args(["--tls-cert", str(cert), "--tls-key", str(key)])
    assert cli.resolve_tls(a) == (cert, key, False)
    monkeypatch.setenv("STATE_DIRECTORY", str(tmp_path / "state"))  # systemd StateDirectory=
    c2, k2, self_signed = cli.resolve_tls(cli.parse_args(["--https"]))
    assert self_signed and c2.parent == tmp_path / "state"


def test_data_dir_per_os(monkeypatch, tmp_path):
    monkeypatch.setenv("TREX_GUI_DATA_DIR", str(tmp_path))
    assert tls.default_data_dir() == tmp_path
    monkeypatch.delenv("TREX_GUI_DATA_DIR")
    assert tls.default_data_dir().name == "trex-gui"


def test_self_signed_with_very_long_host_name(tmp_path, monkeypatch):
    long_fqdn = "runner-" + "x" * 70 + ".example.internal"  # > 64 chars (CN limit)
    monkeypatch.setattr(tls.socket, "gethostname", lambda: "short-host")
    monkeypatch.setattr(tls.socket, "getfqdn", lambda: long_fqdn)
    cert, _ = tls.ensure_self_signed(tmp_path)
    c = x509.load_pem_x509_certificate(cert.read_bytes())
    cn = c.subject.get_attributes_for_oid(x509.NameOID.COMMON_NAME)[0].value
    assert cn == "short-host"
    dns = c.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert long_fqdn in dns.get_values_for_type(x509.DNSName)  # SAN keeps the full name


def test_cn_fallback_when_all_names_too_long(tmp_path, monkeypatch):
    monkeypatch.setattr(tls, "default_sans", lambda extra=None: ["y" * 80])
    cert, _ = tls.ensure_self_signed(tmp_path)
    c = x509.load_pem_x509_certificate(cert.read_bytes())
    assert c.subject.get_attributes_for_oid(x509.NameOID.COMMON_NAME)[0].value == "trex-gui"


def test_seed_servers(monkeypatch, tmp_path):
    monkeypatch.setenv("TREX_GUI_SEED_SERVERS", "TRex-Demo=127.0.0.1;Lab B=10.0.0.9:4511")
    s = cli.build_settings(cli.parse_args(["--data-dir", str(tmp_path)]))
    assert [(e.name, e.host, e.sync_port, e.async_port) for e in s.seed_servers] == [
        ("TRex-Demo", "127.0.0.1", 4501, 4500),
        ("Lab B", "10.0.0.9", 4511, 4510),
    ]
    assert s.servers_file == tmp_path / "servers.json"
    with pytest.raises(SystemExit):
        cli.parse_seed("no-equals-sign")
