"""Install process-wide defaults before pytest imports conftest or the product."""

import socket
import sys
from typing import NoReturn

import pytest


def refuse_external_access(*_args: object, **_kwargs: object) -> NoReturn:
    pytest.fail("Live network or credential access blocked during collection.")


if any(name == "keydash" or name.startswith("keydash.") for name in sys.modules):
    pytest.fail("Product imported before isolation.")

isolation = pytest.MonkeyPatch()
for method in ("connect", "connect_ex", "sendto", "send", "sendall"):
    isolation.setattr(socket.socket, method, refuse_external_access)
for method in (
    "create_connection",
    "getaddrinfo",
    "gethostbyname",
    "gethostbyname_ex",
    "gethostbyaddr",
    "getnameinfo",
):
    isolation.setattr(socket, method, refuse_external_access)
for method in ("get_password", "set_password", "delete_password", "get_credential"):
    isolation.setattr(f"keyring.{method}", refuse_external_access)
    isolation.setattr(f"keyring.core.{method}", refuse_external_access)
    isolation.setattr(
        f"keyring.backends.Windows.WinVaultKeyring.{method}",
        refuse_external_access,
    )
isolation.setattr("keyring.get_keyring", refuse_external_access)
isolation.setattr("keyring.core.get_keyring", refuse_external_access)
isolation.setattr("keyring.backends.Windows.WinVaultKeyring", refuse_external_access)
