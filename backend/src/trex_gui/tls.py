"""TLS support for HTTPS on 443 (D-015): a self-signed certificate by default, or a custom
certificate/key pair. Works the same on Linux, macOS and Windows."""

from __future__ import annotations

import datetime as dt
import ipaddress
import os
import socket
import ssl
import sys
from pathlib import Path

CERT_NAME = "self-signed-cert.pem"
KEY_NAME = "self-signed-key.pem"
VALIDITY_DAYS = 3 * 365
RENEW_BEFORE_DAYS = 30


class TlsError(RuntimeError):
    pass


def default_data_dir() -> Path:
    """Where generated files (self-signed certificate) live, per OS. systemd's StateDirectory=
    sets $STATE_DIRECTORY (e.g. /var/lib/trex-gui)."""
    if os.environ.get("TREX_GUI_DATA_DIR"):
        return Path(os.environ["TREX_GUI_DATA_DIR"])
    if os.environ.get("STATE_DIRECTORY"):  # systemd: may list several dirs, os.pathsep-separated
        return Path(os.environ["STATE_DIRECTORY"].split(os.pathsep)[0])
    home = Path.home()
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or home / "AppData" / "Local")
    elif sys.platform == "darwin":
        base = home / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or home / ".local" / "share")
    return base / "trex-gui"


def default_sans(extra: list[str] | None = None) -> list[str]:
    names = ["localhost", "127.0.0.1", "::1"]
    for n in (socket.gethostname(), socket.getfqdn()):
        if n and n not in names:
            names.append(n)
    for n in extra or []:
        if n and n not in names:
            names.append(n)
    return names


def _san_entries(names: list[str]):
    from cryptography import x509

    out = []
    for n in names:
        try:
            out.append(x509.IPAddress(ipaddress.ip_address(n)))
        except ValueError:
            out.append(x509.DNSName(n))
    return out


def generate_self_signed(cert_path: Path, key_path: Path, names: list[str]) -> None:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    key = ec.generate_private_key(ec.SECP256R1())
    # X.509 limits the CN to 64 characters (long FQDNs exist, e.g. on macOS CI runners);
    # browsers only look at the SANs, which have no such limit.
    preferred = names[3:] + names[:1]
    cn = next((n for n in preferred if 0 < len(n) <= 64), "trex-gui")
    subject = x509.Name(
        [
            x509.NameAttribute(NameOID.COMMON_NAME, cn),
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "TRex GUI (self-signed)"),
        ]
    )
    now = dt.datetime.now(dt.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5))
        .not_valid_after(now + dt.timedelta(days=VALIDITY_DAYS))
        .add_extension(x509.SubjectAlternativeName(_san_entries(names)), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .sign(key, hashes.SHA256())
    )
    cert_path.parent.mkdir(parents=True, exist_ok=True)
    key_bytes = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    # create the key file 0600 from the start (no window where it is world-readable)
    fd = os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(key_bytes)
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))


def _needs_renewal(cert_path: Path) -> bool:
    from cryptography import x509

    try:
        cert = x509.load_pem_x509_certificate(cert_path.read_bytes())
    except (OSError, ValueError):
        return True
    remaining = cert.not_valid_after_utc - dt.datetime.now(dt.timezone.utc)
    return remaining < dt.timedelta(days=RENEW_BEFORE_DAYS)


def ensure_self_signed(data_dir: Path, extra_sans: list[str] | None = None) -> tuple[Path, Path]:
    """Return (cert, key) paths, generating a self-signed pair if missing or about to expire."""
    cert, key = data_dir / CERT_NAME, data_dir / KEY_NAME
    if not cert.is_file() or not key.is_file() or _needs_renewal(cert):
        try:
            generate_self_signed(cert, key, default_sans(extra_sans))
        except OSError as e:
            raise TlsError(f"cannot write self-signed certificate to {data_dir}: {e}") from e
    return cert, key


def check_pair(cert: Path, key: Path) -> None:
    """Fail early (before binding) if a custom certificate/key pair cannot be used."""
    for p in (cert, key):
        if not p.is_file():
            raise TlsError(f"TLS file not found: {p}")
    try:
        ssl.create_default_context(ssl.Purpose.CLIENT_AUTH).load_cert_chain(cert, key)
    except (ssl.SSLError, OSError) as e:
        raise TlsError(f"cannot use certificate {cert} with key {key}: {e}") from e


def describe(cert: Path) -> str:
    from cryptography import x509

    c = x509.load_pem_x509_certificate(cert.read_bytes())
    try:
        san = c.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        names = [str(v) for v in san.get_values_for_type(x509.DNSName)] + [
            str(v) for v in san.get_values_for_type(x509.IPAddress)
        ]
    except x509.ExtensionNotFound:
        names = []
    return (
        f"{c.subject.rfc4514_string()}; valid until {c.not_valid_after_utc:%Y-%m-%d}; "
        f"names: {', '.join(names) or '-'}"
    )
