from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Protocol

from fit.domain.features import Features
from fit.domain.outcomes import OrderEvent

if TYPE_CHECKING:
    from fit.service.access import Sessions
    from fit.service.analytics import AnalysisRepository
    from fit.service.embed import EmbedRepository
    from fit.service.inventory import InventoryRepository
    from fit.service.monitoring import MonitoringRepository
    from fit.service.office import OfficeRepository
    from fit.service.people import OperationsRepository, ProfileRepository
    from fit.service.rollout import Release, Trial
    from fit.service.showcase import ShowcaseRepository

from fit.domain.fit import FitScore, Variant


class Conflict(Exception):
    pass


class Forbidden(Exception):
    pass


class Unavailable(Exception):
    pass


class Missing(Exception):
    pass


@dataclass(frozen=True)
class Actor:
    shop: str
    session: str
    owner: str
    role: str
    authenticated: bool = False

    def allow(self, *roles: str):
        if self.role not in roles:
            raise Forbidden("role")


@dataclass(frozen=True)
class Snapshot:
    version: str | None
    items: list[Variant]


@dataclass(frozen=True)
class Prediction:
    version: str
    scores: list[FitScore]


@dataclass(frozen=True)
class Job:
    id: int
    digest: str
    object_key: str
    attempt: int


@dataclass(frozen=True)
class Problem:
    number: int
    batch: str
    reason: str


class CatalogRepository(Protocol):
    def lease(self) -> Job | None: ...
    def publish(self, job: Job, items: list[Variant], errors: list[Problem]) -> None: ...
    def retry(self, job: Job) -> None: ...
    def snapshot(self, style: str) -> Snapshot: ...
    def enqueue(self, digest: str, object_key: str) -> str: ...


class DecisionStore(Protocol):
    def release(self) -> Release | None: ...
    def record_trial(self, decision_id: str, trial: Trial) -> None: ...
    def capture(
        self, decision_id: str, features: list[Features], scores: dict[str, FitScore] | None
    ) -> None: ...
    def hip_rating(self) -> str | None: ...
    def claim(self, key: str, digest: str) -> dict | None: ...
    def complete(self, key: str, result: dict) -> None: ...


class FitScorer(Protocol):
    def score_batch(self, rows: list[Features], version: str) -> Prediction: ...


class StockGateway(Protocol):
    def check(self, sku: str) -> int: ...
    def update(self, sku: str, quantity: int, observed_at: datetime) -> None: ...


class BlobStore(Protocol):
    def put(self, key: str, content: bytes) -> None: ...
    def put_once(self, key: str, content: bytes) -> None: ...
    def get(self, key: str) -> bytes: ...
    def delete(self, key: str) -> None: ...


class EventStore(Protocol):
    def record(self, event: OrderEvent) -> bool: ...
    def until(self, as_of: datetime) -> list[OrderEvent]: ...
    def reconcile(self, day: str, expected: int, complete: bool) -> dict: ...
    def reconcile_daily(self) -> None: ...
    def current(self) -> bool: ...


class Unit(Protocol):
    catalog: CatalogRepository
    decisions: DecisionStore
    stock: StockGateway
    profiles: ProfileRepository
    operations: OperationsRepository
    office: OfficeRepository
    showcase: ShowcaseRepository
    inventory: InventoryRepository
    embed: EmbedRepository
    analysis: AnalysisRepository
    monitoring: MonitoringRepository
    sessions: Sessions
    events: EventStore


class Transactions(Protocol):
    def __call__(
        self, actor: Actor, *, consistent: bool = False, revoking: bool = False
    ) -> AbstractContextManager[Unit]: ...
