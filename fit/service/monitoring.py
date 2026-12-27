from datetime import UTC, date, datetime
from typing import Protocol

from fit.service.ports import Actor, BlobStore, Transactions


class MonitoringRepository(Protocol):
    def count_visit(self) -> None: ...
    def usage(self, start: date, end: date) -> dict: ...
    def indicators(self) -> dict: ...
    def expire(self) -> int: ...
    def expired_upload(self) -> tuple[int, str] | None: ...
    def cleared(self, job_id: int) -> None: ...


def month(day: date) -> tuple[date, date]:
    return day.replace(day=1), date(day.year + int(day.month == 12), day.month % 12 + 1, 1)


def shift(sizes: list[dict]) -> float | None:
    a = sum(x["recent"] for x in sizes)
    b = sum(x["previous"] for x in sizes)
    if not a or not b:
        return None
    return sum(abs(x["recent"] / a - x["previous"] / b) for x in sizes) / 2


class Monitoring:
    def __init__(self, transactions: Transactions):
        self.transactions = transactions

    def summary(self, actor: Actor, day: date | None = None):
        actor.allow("admin")
        start, end = month(day or datetime.now(UTC).date())
        with self.transactions(actor) as tx:
            metrics = tx.monitoring.indicators()
            usage = tx.monitoring.usage(start, end)
            metrics["source"]["current"] = tx.events.current()
            metrics["source"]["pilot_ready"] = metrics["source"]["current"] and tx.analysis.ready()
        usage["successful"] = usage["comparisons"] + usage["recommendations"]
        usage["month"] = start.isoformat()
        metrics["usage"] = usage
        metrics["size_shift"] = shift(metrics["sizes"])
        return metrics

    def clean(self, actor: Actor, storage: BlobStore):
        actor.allow("worker")
        with self.transactions(actor) as tx:
            count = tx.monitoring.expire()
        with self.transactions(actor) as tx:
            upload = tx.monitoring.expired_upload()
            if upload:
                job_id, key = upload
                storage.delete(key)
                tx.monitoring.cleared(job_id)
        return bool(count or upload)
