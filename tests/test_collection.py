"""Snapshot the guards at module import, before any per-test fixtures run."""

import socket

import pytest

from keydash.infrastructure import key_store
from tests import refuse_external_access

COLLECTION_GUARDS = (
    socket.socket.connect,
    socket.getaddrinfo,
    key_store.Windows.WinVaultKeyring,
)


@pytest.mark.parametrize("guard", COLLECTION_GUARDS)
def test_isolation_precedes_collection(guard):
    assert guard is refuse_external_access
    with pytest.raises(pytest.fail.Exception, match="blocked during collection"):
        guard()
