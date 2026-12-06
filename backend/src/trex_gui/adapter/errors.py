"""Typed errors. Adapters map TRex client exceptions (TRexError and others) onto these."""

from __future__ import annotations


class TrexGuiError(Exception):
    """Base class. ``code`` is a stable machine-readable identifier used by the bridge API."""

    code = "trex_error"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class NotConnectedError(TrexGuiError):
    code = "not_connected"


class ConnectionFailedError(TrexGuiError):
    code = "connection_failed"


class ApiTimeoutError(TrexGuiError):
    code = "timeout"


class ApiVersionMismatchError(TrexGuiError):
    code = "api_version_mismatch"


class PortNotAcquiredError(TrexGuiError):
    code = "port_not_acquired"


class PortOwnedError(TrexGuiError):
    code = "port_owned"


class InvalidProfileError(TrexGuiError):
    code = "invalid_profile"


class InvalidStateError(TrexGuiError):
    code = "invalid_state"


class ClientNotFoundError(TrexGuiError):
    """The official TRex Python client could not be located/imported (TREX_CLIENT_PATH)."""

    code = "client_not_found"


class ServerNotFoundError(TrexGuiError):
    """No saved server with that id (server database, #18)."""

    code = "server_not_found"


class NameConflictError(TrexGuiError):
    """A saved server with that name already exists (#18)."""

    code = "name_conflict"


class PortGroupError(TrexGuiError):
    """Invalid port group definition (#21)."""

    code = "invalid_port_group"


class InvalidImportError(TrexGuiError):
    """A server list to import is not valid YAML/JSON or has invalid entries (#35)."""

    code = "invalid_import"


class ServerModeError(TrexGuiError):
    """The server runs another TRex mode than the client asked for (STL vs ASTF, #8). The
    session manager catches it and connects with the matching adapter."""

    code = "server_mode"

    def __init__(self, message: str, server_mode: str) -> None:
        super().__init__(message)
        self.server_mode = server_mode
