from collections.abc import Callable
from datetime import UTC, date, datetime, tzinfo
from uuid import uuid4

from keydash.adapters.base import ProviderAdapter
from keydash.application.accounting import PricingService, by_day, totals
from keydash.domain import (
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


class KeyService:
    def __init__(
        self,
        store: Store,
        history: History,
        capture: Callable[[Callable[[], str], Callable[[], None]], Secret],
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
        self._keys = keys
        self._history = history
        self._provider = provider
        self._pricing = pricing
        self._clock = clock
        self._new_request_id = new_request_id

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
    ) -> Card | RecordedWithoutCard | Failure:
        key = self._keys.resolve(key_id)
        if (
            not prompt.strip()
            or not self._keys.safe_text(prompt)
            or key.provider != "Fake"
        ):
            message = "Enter a test prompt for a demo key."
            raise InputError(message)
        request = Prompt(self._new_request_id(), MODEL, prompt)
        secret = self._keys.credential(key_id)
        at = self._clock()
        result = self._provider.test_prompt(request, secret)
        if result.failure is not None:
            report(result.failure)
            return result.failure
        cost = self._pricing.cost(request.model, result.usage)
        self._history.record(
            LedgerEntry(request.id, key, request.model, at, result.usage, cost),
        )
        # A read error after the commit must never invite another submission.
        try:
            return self.card(key_id)
        except Exception:
            return RecordedWithoutCard(key_id, request.id)
