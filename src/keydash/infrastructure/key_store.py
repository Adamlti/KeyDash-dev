"""The only credential input and persistence boundary."""

import re
from collections.abc import Callable
from secrets import randbelow
from uuid import uuid4

from keyring.backends import Windows

from keydash.domain import InputError, KeyId, Secret, StoreError

DEMO = re.compile(r"test-key-not-real-[0-9]{4}")


class _Credential(Secret):
    __slots__ = ("_value",)

    def __init__(self, value: str) -> None:
        if not DEMO.fullmatch(value):
            message = "Use the demo key format shown below."
            raise InputError(message)
        self._value = value

    def __repr__(self) -> str:
        return "•••" + self._value[-4:]

    def reveal(self) -> str:
        return self._value

    def persist(self, backend: Windows.WinVaultKeyring, identity: KeyId) -> None:
        backend.set_password(_service(identity), identity, self._value)


def capture(read: Callable[[], str], clear: Callable[[], None]) -> Secret:
    try:
        return _Credential(read())
    finally:
        clear()


def _service(identity: KeyId) -> str:
    return f"Keydash/demo/{identity}"


def _protect[T](operation: Callable[[], T]) -> T:
    # Detach even the implicit exception context from backend messages.
    try:
        return operation()
    except Exception:
        failure = StoreError()
    raise failure


class KeyStore:
    def __init__(self) -> None:
        def open_vault() -> Windows.WinVaultKeyring:
            vault = Windows.WinVaultKeyring()
            vault.persist = "local machine"
            return vault

        self._backend = _protect(open_vault)

    def save(self, identity: KeyId, secret: Secret) -> None:
        if not isinstance(secret, _Credential):
            raise StoreError
        _protect(lambda: secret.persist(self._backend, identity))

    def load(self, identity: KeyId) -> Secret:
        def retrieve() -> Secret:
            value = self._backend.get_password(_service(identity), identity)
            if value is None:
                raise StoreError
            return _Credential(value)

        return _protect(retrieve)

    def remove(self, identity: KeyId) -> None:
        _protect(lambda: self._backend.delete_password(_service(identity), identity))

    def verify_disposable(self) -> None:
        """Explicit packaging check. Touch only a fresh, probe-specific target."""
        identity = KeyId(f"probe-{uuid4().hex}")
        target = _service(identity)

        def read() -> str | None:
            return self._backend.get_password(target, identity)

        if _protect(read) is not None:
            raise StoreError
        synthetic = f"test-key-not-real-{randbelow(10_000):04d}"
        try:
            self.save(identity, _Credential(synthetic))
            if _protect(read) != synthetic:
                raise StoreError
        finally:
            self.remove(identity)
        if _protect(read) is not None:
            raise StoreError
