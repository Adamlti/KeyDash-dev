from collections.abc import Callable
from datetime import UTC, date, datetime, tzinfo
from typing import Protocol
from uuid import uuid4

from keydash.adapters.base import ProviderAdapter
from keydash.application.accounting import PricingService, by_day, totals
from keydash.application.billing import BillingService
from keydash.domain import (
    LIVE_MODELS,
    Card,
    Failure,
    History,
    InputError,
    KeyId,
    KeyRef,
    LedgerEntry,
    Prompt,
    RecordedWithoutCard,
    RequestId,
    Secret,
    Store,
    Totals,
)
from keydash.infrastructure.redaction import contains_credential, report

MODEL = "demo-v1"
PROVIDERS = frozenset({"Fake", "Gemini", "OpenAI", "Anthropic", "Custom"})


def _now() -> datetime:
    return datetime.now(UTC)


def _new_request_id() -> RequestId:
    return RequestId(uuid4().hex)


class Capture(Protocol):
    def __call__(
        self,
        read: Callable[[], str],
        clear: Callable[[], None],
        provider: str = "Fake",
    ) -> Secret: ...


class KeyService:
    def __init__(
        self,
        store: Store,
        history: History,
        capture: Capture,
    ) -> None:
        self._store = store
        self._history = history
        self.capture = capture

    @staticmethod
    def safe_text(text: str) -> bool:
        return not contains_credential(text)

    def add(
        self,
        name: str,
        provider: str,
        secret: Secret,
        project: str | None = None,
    ) -> KeyRef:
        if provider not in PROVIDERS:
            message = "Choose a supported provider."
            raise InputError(message)
        if secret.provider not in ("Fake", provider):
            message = "Credential does not match the selected provider."
            raise InputError(message)
        label = name.strip()
        project = project.strip() if project else None
        if not label or not self.safe_text(label) or not self.safe_text(project or ""):
            message = "Enter a name separate from the key."
            raise InputError(message)
        if provider == "Gemini" and not project:
            message = "Gemini requires a project label."
            raise InputError(message)
        key = KeyRef(KeyId(uuid4().hex), label, provider, project, repr(secret))
        self._store.save(key.id, secret)
        try:
            self._history.register(key)
        except Exception:
            self._store.remove(key.id)
            raise
        return key

    def keys(self) -> list[KeyRef]:
        return self._history.keys()

    def resolve(self, identity: KeyId) -> KeyRef:
        for key in self.keys():
            if key.id == identity:
                return key
        message = "Select a saved key."
        raise InputError(message)

    def credential(self, identity: KeyId) -> Secret:
        return self._store.load(identity)


class UsageService:
    def __init__(
        self,
        keys: KeyService,
        history: History,
        provider: ProviderAdapter,
        pricing: PricingService,
        clock: Callable[[], datetime] = _now,
        new_request_id: Callable[[], RequestId] = _new_request_id,
    ) -> None:
        self.billing: BillingService | None = None
        self._keys = keys
        self._history = history
        self._adapters: dict[str, ProviderAdapter] = {"Fake": provider}
        self._pricing = pricing
        self._clock = clock
        self._new_request_id = new_request_id

    def connect(self, name: str, adapter: ProviderAdapter) -> None:
        if name not in LIVE_MODELS:
            message = "Unsupported live provider."
            raise InputError(message)
        self._adapters[name] = adapter

    def _entries(self, identity: KeyId) -> list[LedgerEntry]:
        return [row for row in self._history.entries() if row.key.id == identity]

    def daily(self, key_id: KeyId, zone: tzinfo) -> dict[date, Totals]:
        return by_day(self._entries(key_id), zone)

    def card(self, key_id: KeyId) -> Card:
        return Card(self._keys.resolve(key_id), totals(self._entries(key_id)))

    def test_prompt(
        self,
        key_id: KeyId,
        prompt: str,
        *,
        confirmed: str | None = None,
    ) -> Card | RecordedWithoutCard | Failure:
        key = self._keys.resolve(key_id)
        if (
            not prompt.strip()
            or not self._keys.safe_text(prompt)
            or key.provider not in self._adapters
            or key.provider not in ("Fake", confirmed)
        ):
            message = "Check your prompt and confirm the live provider."
            raise InputError(message)
        model = LIVE_MODELS.get(key.provider, MODEL)
        request = Prompt(self._new_request_id(), model, prompt)
        secret = self._keys.credential(key_id)
        at = self._clock()
        if secret.provider != key.provider:
            return Failure.BLOCKED
        result = self._adapters[key.provider].test_prompt(request, secret)
        if result.failure is not None:
            report(result.failure)
            return result.failure
        try:
            cost = self._pricing.cost(request.model, result.usage)
            self._history.record(
                LedgerEntry(request.id, key, request.model, at, result.usage, cost),
            )
        except Exception:
            if key.provider != "Fake":
                return Failure.UNCERTAIN
            raise
        # A read error after the commit must never invite another submission.
        try:
            return self.card(key_id)
        except Exception:
            return RecordedWithoutCard(key_id, request.id)
