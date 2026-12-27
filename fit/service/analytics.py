from datetime import UTC, datetime
from typing import Protocol
from uuid import uuid4

from fit.domain.experiment import batches, economic_report, group, sample_size
from fit.domain.fit import FitPolicy
from fit.domain.outcomes import OutcomeBuilder, cancelled_before_delivery
from fit.service.ports import Actor, Conflict, Transactions


class AnalysisRepository(Protocol):
    def plan(self, running: bool = False) -> dict | None: ...
    def start(
        self, code: str, salt: str, target: int, guard: float, cost: int, policy: str
    ) -> None: ...
    def stop(self, code: str) -> None: ...
    def assign(self, code: str, identity: str, arm: str) -> dict: ...
    def opened(self, code: str, identity: str) -> None: ...
    def visitors(self, code: str) -> list[dict]: ...
    def lines(self, code: str | None = None) -> dict[str, dict]: ...
    def enabled(self) -> bool: ...
    def ready(self) -> bool: ...
    def frozen(self) -> bool: ...


class Analytics:
    def __init__(self, transactions: Transactions):
        self.transactions = transactions

    def start(self, actor: Actor, code: str, sd: float, effect: float, guard: float, cost: int):
        actor.allow("admin")
        target = sample_size(sd, effect)
        if target > 2_000_000_000:
            raise Conflict("volume")
        with self.transactions(actor) as tx:
            if not tx.events.current():
                raise Conflict("reconciliation")
            if not tx.analysis.ready():
                raise Conflict("reason_quality")
            tx.analysis.start(code, uuid4().hex, target, guard, cost, FitPolicy.version)
            tx.operations.audit("start_experiment", code)
        return {"code": code, "required_per_arm": target}

    def stop(self, actor: Actor, code: str):
        actor.allow("admin")
        with self.transactions(actor) as tx:
            tx.analysis.stop(code)
            tx.operations.audit("stop_experiment", code)

    def visit(self, actor: Actor) -> dict:
        actor.allow("shopper")
        with self.transactions(actor) as tx:
            tx.monitoring.count_visit()
            plan = tx.analysis.plan(True)
            if not plan:
                return {"enabled": tx.analysis.enabled(), "visit_id": None}
            identity, arm = group(plan["salt"], actor.owner)
            choice = tx.analysis.assign(plan["code"], identity, arm)
            return {"enabled": choice["arm"] == "widget", "visit_id": choice["visit_id"]}

    def open(self, actor: Actor):
        actor.allow("shopper")
        with self.transactions(actor) as tx:
            plan = tx.analysis.plan(True)
            if plan:
                tx.analysis.opened(plan["code"], group(plan["salt"], actor.owner)[0])

    def summary(self, actor: Actor):
        actor.allow("analyst", "admin", "manager")
        with self.transactions(actor, consistent=True) as tx:
            plan = tx.analysis.plan()
            current = tx.events.current()
            as_of = datetime.now(UTC)
            all_events = tx.events.until(as_of)
            mature = OutcomeBuilder().build_as_of(all_events, as_of)
            if actor.role == "manager":
                return {"current": current, "batches": batches(mature, tx.analysis.lines())}
            if not plan:
                return {"current": current, "experiment": None}
            result = economic_report(
                plan,
                tx.analysis.visitors(plan["code"]),
                tx.analysis.lines(plan["code"]),
                mature,
                cancelled_before_delivery(all_events),
                current,
            )
            return {"current": current, "experiment": result}
