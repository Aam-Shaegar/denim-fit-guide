from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from fit.service.access import Sessions
    from fit.service.people import OperationsRepository, ProfileRepository

from fit.domain.fit import Compared, FitScore, Request, Variant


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
class OrderEvent:
    event_id: str
    line_id: str
    sku: str
    kind: str
    occurred_at: datetime
    quantity: int = 1
    decision_id: str | None = None
    exchange_parent_id: str | None = None
    reason: str | None = None
    window_days: int = 14
    schema_version: int = 1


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
    def claim(self, key: str, digest: str) -> dict | None: ...
    def complete(self, key: str, result: dict) -> None: ...


class FitScorer(Protocol):
    def score_batch(self, req: Request, options: list[Compared]) -> Prediction: ...


class StockGateway(Protocol):
    def check(self, sku: str) -> int: ...
    def update(self, sku: str, quantity: int, observed_at: datetime) -> None: ...


class BlobStore(Protocol):
    def put(self, key: str, content: bytes) -> None: ...
    def get(self, key: str) -> bytes: ...
    def delete(self, key: str) -> None: ...


class EventStore(Protocol):
    def record(self, event: OrderEvent) -> bool: ...


class Unit(Protocol):
    catalog: CatalogRepository
    decisions: DecisionStore
    stock: StockGateway
    profiles: ProfileRepository
    operations: OperationsRepository
    sessions: Sessions
    events: EventStore


type Transactions = Callable[[Actor], AbstractContextManager[Unit]]
