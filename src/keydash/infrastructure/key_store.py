"""The only credential input and persistence boundary."""

import re
from collections.abc import Callable
from secrets import randbelow
from uuid import uuid4

from keyring.backends import Windows

from keydash.domain import InputError, KeyId, Secret, StoreError
from keydash.infrastructure.redaction import ADMIN_KEY, KEY_FORMATS

DEMO = re.compile(r"test-key-not-real-[0-9]{4}")


class _Credential(Secret):
    __slots__ = ("_value", "provider")

    def __init__(self, value: str) -> None:
        self.provider = identify(value)
        self._value = value

    def __repr__(self) -> str:
        return "•••" + self._value[-4:]

    def reveal(self) -> str:
        return self._value

    def persist(self, backend: Windows.WinVaultKeyring, identity: KeyId) -> None:
        if ADMIN_KEY.match(self._value):
            message = "Use an ordinary prompt key. Admin keys belong in Billing."
            raise InputError(message)
        target = _service(identity)
        _protect(lambda: backend.set_password(target, identity, self._value))


def identify(value: str) -> str:
    if DEMO.fullmatch(value):
        return "Fake"
    for provider, pattern in KEY_FORMATS.items():
        if pattern.fullmatch(value):
            return provider
    message = "Enter a valid credential for the selected provider."
    raise InputError(message)


def permits_reports(secret: Secret, provider: str) -> bool:
    return (
        isinstance(secret, _Credential)
        and provider == secret.provider == "OpenRouter"
        and identify(secret._value) == provider
    )


def capture(
    read: Callable[[], str],
    clear: Callable[[], None],
    provider: str = "Fake",
) -> Secret:
    try:
        secret = _Credential(read())
        if secret.provider != provider:
            message = "Credential does not match the selected provider."
            raise InputError(message)
        return secret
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
        secret.persist(self._backend, identity)

    def load(self, identity: KeyId) -> Secret:
        def retrieve() -> Secret:
            value = self._backend.get_password(_service(identity), identity)
            if value is None:
                raise StoreError
            return _Credential(value)

        return _protect(retrieve)

    def remove(self, identity: KeyId) -> None:
        _protect(lambda: self._backend.delete_password(_service(identity), identity))

    def remove_if_present(self, identity: KeyId) -> None:
        def remove() -> None:
            target = _service(identity)
            if self._backend.get_password(target, identity) is not None:
                self._backend.delete_password(target, identity)

        _protect(remove)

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
