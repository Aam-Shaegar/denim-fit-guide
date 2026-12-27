import hmac
from datetime import date, datetime
from time import time

from fit.domain.outcomes import Outcome, OutcomeBuilder
from fit.service.access import Access, require_integration
from fit.service.ports import Actor, Forbidden, Transactions


def signature(key: str, shop: str, timestamp: int, body: bytes) -> str:
    content = f"{shop}.{timestamp}.".encode() + body
    return hmac.digest(key.encode(), content, "sha256").hex()


def verify(access: Access, shop: str, timestamp: int, body: bytes, value: str) -> Actor:
    config = access.shops.get(shop)
    now = time()
    if not config or not now - 300 <= timestamp <= now + 300:
        raise Forbidden("event_time")
    expected = signature(config.event_key, shop, timestamp, body)
    if not hmac.compare_digest(expected.encode(), value.encode()):
        raise Forbidden("signature")
    return Actor(shop, "events", "orders", "integration")


class Outcomes:
    def __init__(self, transactions: Transactions):
        self.transactions = transactions

    def reconcile(self, actor: Actor, day: date, expected: int, complete: bool):
        actor.allow("integration")
        with self.transactions(actor) as tx:
            require_integration(tx.sessions)
            return tx.events.reconcile(day.isoformat(), expected, complete)

    def build(self, actor: Actor, as_of: datetime) -> list[Outcome]:
        actor.allow("worker")
        with self.transactions(actor) as tx:
            return OutcomeBuilder().build_as_of(tx.events.until(as_of), as_of)
