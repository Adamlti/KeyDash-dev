"""Values shared between the desktop, services and their ports."""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import NewType, Protocol

KeyId = NewType("KeyId", str)
RequestId = NewType("RequestId", str)


REPORT_DAYS = 30
LIVE_MODELS = {
    "OpenAI": "gpt-5-mini",
    "Anthropic": "claude-haiku-4-5",
    "Gemini": "gemini-3.1-flash-lite",
}


class Secret(ABC):
    __slots__ = ()
    provider: str

    @abstractmethod
    def reveal(self) -> str: ...

    @abstractmethod
    def __repr__(self) -> str: ...

    def __reduce__(self) -> tuple[object, ...]:
        message = "Credentials cannot be serialized."
        raise TypeError(message)


class StoreError(Exception):
    def __init__(self) -> None:
        super().__init__("Check Windows Credential Manager. Storage unavailable.")


class InputError(ValueError):
    """Safe validation message suitable for display."""


class StaleChoiceError(InputError):
    """A local record decision no longer matches its reviewed snapshot."""


class AppVersionConflictError(InputError):
    """An app update raced with a newer saved source revision."""


class Failure(StrEnum):
    INVALID = "Invalid key. Check the selected credential."
    LIMITED = "Request limit reached. Try again later."
    MALFORMED = "The provider returned an unreadable response."
    UNAVAILABLE = "The provider could not complete the request."
    BLOCKED = "Destination or redirect blocked."
    STORAGE = "Cannot read the key. Check Windows Credential Manager."
    LOCAL = "Could not complete the local operation."
    UNCERTAIN = "Request may have been billed. Check provider activity before retrying."
    DENIED = "Access denied. Check account permissions and model access."


@dataclass(frozen=True, slots=True)
class KeyRef:
    id: KeyId
    name: str
    provider: str
    project: str | None
    mask: str


@dataclass(frozen=True, slots=True)
class Usage:
    inputs: int
    outputs: int

    def __post_init__(self) -> None:
        for count in (self.inputs, self.outputs):
            if type(count) is not int or count < 0:
                message = "Token counts must be nonnegative integers."
                raise ValueError(message)


@dataclass(frozen=True, slots=True)
class Prompt:
    id: RequestId
    model: str
    text: str


@dataclass(frozen=True, slots=True)
class PromptResult:
    usage: Usage | None = None
    failure: Failure | None = None


def _validate_amount(at: datetime, amount: int | None) -> None:
    if at.utcoffset() is None:
        message = "A timezone is required."
        raise ValueError(message)
    if amount is not None and (type(amount) is not int or amount < 0):
        message = "Amounts must be nonnegative integer micro-dollars."
        raise ValueError(message)


@dataclass(frozen=True, slots=True)
class LedgerEntry:
    id: RequestId
    key: KeyRef
    model: str
    at: datetime
    usage: Usage | None
    cost: int | None

    def __post_init__(self) -> None:
        _validate_amount(self.at, self.cost)
        if self.usage is None and self.cost is not None:
            message = "Unknown usage cannot have a known cost."
            raise ValueError(message)


@dataclass(frozen=True, slots=True)
class Price:
    inputs: Decimal
    outputs: Decimal

    def __post_init__(self) -> None:
        for rate in (self.inputs, self.outputs):
            if not isinstance(rate, Decimal) or not rate.is_finite() or rate < 0:
                message = "Rates must be finite nonnegative decimals."
                raise ValueError(message)


@dataclass(frozen=True, slots=True)
class Anchor:
    at: datetime
    amount: int

    def __post_init__(self) -> None:
        _validate_amount(self.at, self.amount)


@dataclass(frozen=True, slots=True)
class Estimate:
    anchor: Anchor
    amount: int | None

    @property
    def label(self) -> str:
        return f"Estimated since {self.anchor.at.date().isoformat()}"


@dataclass(frozen=True, slots=True)
class Totals:
    requests: int
    usage: Usage | None
    cost: int | None
    requests_known: bool = True


@dataclass(frozen=True, slots=True)
class Card:
    key: KeyRef
    totals: Totals


@dataclass(frozen=True, slots=True)
class RecordedWithoutCard:
    """The ledger committed this request, but its updated totals could not load."""

    key_id: KeyId
    request_id: RequestId


class Store(Protocol):
    def save(self, identity: KeyId, secret: Secret) -> None: ...
    def load(self, identity: KeyId) -> Secret: ...
    def remove(self, identity: KeyId) -> None: ...


class History(Protocol):
    def register(self, key: KeyRef) -> None: ...
    def keys(self) -> list[KeyRef]: ...
    def record(self, entry: LedgerEntry) -> None: ...
    def entries(self) -> list[LedgerEntry]: ...


@dataclass(frozen=True, slots=True)
class BillingScope:
    provider: str
    account: str
    source: str


@dataclass(frozen=True, slots=True)
class ReportKey:
    id: KeyId
    provider: str
    name: str
    mask: str
    revision: int = 0
    checked: datetime | None = None
    active: bool = True
    removal_pending: bool = False


@dataclass(frozen=True, slots=True)
class Snapshot:
    day: date
    daily: int
    weekly: int | None
    monthly: int | None
    total: int | None
    remaining: int | None


@dataclass(frozen=True, slots=True)
class DailyCharge:
    day: date
    micros: int
    updated: datetime


class BillingHistory(Protocol):
    def accounts(self, provider: str, source: str) -> list[str]: ...
    def charges(self, scope: BillingScope) -> list[DailyCharge]: ...
    def save_charges(
        self,
        scope: BillingScope,
        rows: list[DailyCharge],
        window: tuple[date, date] | None = None,
    ) -> None: ...


class StaleReportError(InputError):
    """A concurrent change invalidated an open report or link."""


@dataclass(frozen=True, slots=True)
class ReportVersion:
    revision: int = 0
    manual: int = 0


@dataclass(frozen=True, slots=True)
class ReportLink:
    scope: BillingScope
    path: str
    usage: bool
    billing: bool
    version: ReportVersion = field(default=ReportVersion(), compare=False)


@dataclass(frozen=True, slots=True)
class AppFolder:
    scope: BillingScope
    path: str | None
    revision: int = 0


@dataclass(frozen=True, slots=True)
class Observation:
    identity: str
    day: date
    usage: Usage
    at: datetime


@dataclass(frozen=True, slots=True)
class Conflict:
    folder: AppFolder = field(repr=False)
    identity: str
    version: str
    options: tuple[Observation, ...]
    selected: Observation | None = None


@dataclass(frozen=True, slots=True)
class CollectionState:
    folder: AppFolder
    choices: dict[str, str]
    changed: bool


class TrackingHistory(History, BillingHistory, Protocol):
    def folders(self) -> list[AppFolder]: ...
    def set_folder(self, folder: AppFolder) -> None: ...
    def collected(self, scope: BillingScope) -> dict[date, Totals]: ...
    def collect(
        self,
        folder: AppFolder,
        rows: list[Observation],
        versions: dict[str, str],
    ) -> CollectionState: ...
    def save_choice(
        self,
        conflict: Conflict,
        choice: Observation,
        selection: str,
        expected: str | None,
    ) -> AppFolder: ...
    def report_state(
        self,
    ) -> tuple[list[ReportLink], dict[BillingScope, ReportVersion]]: ...
    def unlink(self, scope: BillingScope, expected: ReportVersion) -> None: ...
    def usage_accounts(self, provider: str) -> list[str]: ...
    def report_data(
        self,
        scope: BillingScope,
    ) -> tuple[dict[date, Totals], dict[date, int]]: ...
    def save_report(
        self,
        link: ReportLink,
        counts: dict[date, Totals],
        costs: list[DailyCharge],
        *,
        automatic: bool,
    ) -> None: ...


class CostReader(Protocol):
    def fetch(
        self,
        provider: str,
        secret: Secret,
        end: date,
    ) -> dict[date, Decimal] | Failure: ...
