from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import uuid4

from fit.domain.fit import Garment
from fit.service.ports import Actor, Forbidden, Transactions


@dataclass(frozen=True)
class TrainingEligibility:
    def allows(self, profile: dict | None, captured: datetime) -> bool:
        return bool(
            profile
            and profile["training"]
            and not profile["deleted_at"]
            and captured >= profile["consent_at"]
        )


class ProfileRepository(Protocol):
    def consent(self, history: bool, training: bool) -> None: ...
    def status(self, lock: bool = False) -> dict | None: ...
    def items(self) -> list[dict]: ...
    def save(self, identity: str, label: str, item: Garment, revision: int) -> None: ...
    def forget(self) -> None: ...
    def purge(self) -> int: ...
    def inputs(self) -> list[dict]: ...


@dataclass(frozen=True)
class QualityPage:
    batch: str | None = None
    sku: str | None = None
    issue_page: int = 1
    item_page: int = 1
    job_page: int = 1


class OperationsRepository(Protocol):
    def audit(self, action: str, target: str) -> None: ...
    def diagnostic(self, decision_id: str) -> dict: ...
    def settings(self) -> dict: ...
    def configure(self, revision: int, enabled: bool, integration: bool, days: int) -> None: ...
    def role(self, owner: str, role: str | None) -> None: ...
    def domain(self, origin: str, active: bool) -> None: ...
    def queue(self, page: QualityPage) -> dict: ...
    def task(self, batch: str, problem: str) -> int: ...
    def inspect(self, identity: int, version: str) -> None: ...
    def isolate(self, batch: str, active: bool) -> None: ...


class People:
    def __init__(self, transactions: Transactions):
        self.transactions = transactions

    def profile(self, actor: Actor) -> dict:
        actor.allow("shopper")
        with self.transactions(actor) as tx:
            state = tx.profiles.status()
            if state and state["deleted_at"]:
                raise Forbidden("deleted")
            return {"consent": state, "items": tx.profiles.items() if state else []}

    def consent(self, actor: Actor, store: bool, history: bool, training: bool):
        actor.allow("shopper")
        if not store:
            raise Forbidden("consent_required")
        with self.transactions(actor) as tx:
            tx.profiles.consent(history, training)

    def save(
        self, actor: Actor, identity: str | None, revision: int, label: str, item: Garment
    ) -> str:
        actor.allow("shopper")
        with self.transactions(actor) as tx:
            profile = tx.profiles.status(lock=True)
            if not profile or profile["deleted_at"]:
                raise Forbidden("consent_required")
            key = identity or uuid4().hex
            tx.profiles.save(key, label, item, revision)
            return key

    def delete(self, actor: Actor):
        actor.allow("shopper")
        with self.transactions(actor, revoking=True) as tx:
            tx.profiles.forget()

    def training(self, actor: Actor) -> list[dict]:
        actor.allow("worker")
        rule = TrainingEligibility()
        with self.transactions(actor) as tx:
            return [r for r in tx.profiles.inputs() if rule.allows(r, r["captured_at"])]

    def diagnostic(self, actor: Actor, decision_id: str) -> dict:
        actor.allow("support")
        with self.transactions(actor) as tx:
            return tx.operations.diagnostic(decision_id)

    def settings(self, actor: Actor) -> dict:
        actor.allow("admin")
        with self.transactions(actor) as tx:
            return tx.operations.settings()

    def configure(self, actor: Actor, revision: int, enabled: bool, integration: bool, days: int):
        actor.allow("admin")
        with self.transactions(actor) as tx:
            tx.operations.configure(revision, enabled, integration, days)

    def role(self, actor: Actor, owner: str, role: str | None):
        actor.allow("admin")
        if actor.owner == owner:
            raise Forbidden("self_change")
        with self.transactions(actor) as tx:
            tx.operations.role(owner, role)

    def domain(self, actor: Actor, origin: str, active: bool):
        actor.allow("admin")
        with self.transactions(actor) as tx:
            tx.operations.domain(origin, active)

    def queue(self, actor: Actor, page: QualityPage = QualityPage()) -> dict:
        actor.allow("technologist")
        with self.transactions(actor, consistent=True) as tx:
            return tx.operations.queue(page)

    def task(self, actor: Actor, batch: str, problem: str) -> int:
        actor.allow("manager")
        with self.transactions(actor) as tx:
            return tx.operations.task(batch, problem)

    def inspect(self, actor: Actor, identity: int, version: str, checked: bool):
        actor.allow("technologist")
        if not checked:
            raise Forbidden("control_measurement")
        with self.transactions(actor) as tx:
            tx.operations.inspect(identity, version)

    def isolate(self, actor: Actor, batch: str, active: bool):
        actor.allow("technologist")
        with self.transactions(actor) as tx:
            tx.operations.isolate(batch, active)
