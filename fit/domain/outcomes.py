from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Literal


@dataclass(frozen=True)
class OrderEvent:
    event_id: str
    line_id: str
    sku: str
    kind: Literal[
        "purchase",
        "delivery",
        "cancel",
        "open",
        "close",
        "return",
        "exchange",
        "feedback",
        "correct",
    ]
    occurred_at: datetime
    quantity: int = 1
    decision_id: str | None = None
    exchange_parent_id: str | None = None
    reason: str | None = None
    window_days: int = 14
    schema_version: int = 1
    order_id: str | None = None
    style_id: str | None = None
    visit_id: str | None = None
    margin_kopecks: int = 0
    ratings: dict[str, str] = field(default_factory=dict)
    corrects: str | None = None
    received_at: datetime | None = None
    new_customer: bool | None = None
    new_collection: bool | None = None
    voluntary_pair: bool = False

    @property
    def received(self):
        return self.received_at or self.occurred_at


@dataclass(frozen=True)
class Outcome:
    line_id: str
    sku: str
    decision_id: str | None
    chain: str
    delivered: int
    size_returns: int
    unknown: int
    reasons: dict[str, int]
    ratings: dict[str, str]
    replacements: tuple[str, ...]
    mature_at: datetime
    multiple: bool


def observed(events: list[OrderEvent], as_of: datetime) -> list[OrderEvent]:
    known = [e for e in events if e.occurred_at <= as_of and e.received <= as_of]
    corrections = {}
    for e in sorted(known, key=lambda x: (x.received, x.event_id)):
        if e.kind == "correct":
            corrections[e.corrects] = e
    basic = []
    for e in known:
        if e.kind == "correct":
            continue
        change = corrections.get(e.event_id)
        if (
            change
            and change.line_id == e.line_id
            and change.sku == e.sku
            and e.kind in ("exchange", "return")
        ):
            e = replace(e, reason=change.reason, received_at=max(e.received, change.received))
        basic.append(e)
    return sorted(basic, key=lambda x: (x.occurred_at, x.received, x.event_id))


def cancelled_before_delivery(events: list[OrderEvent]) -> set[str]:
    cancellations = {}
    deliveries = {}
    for event in events:
        if event.kind not in ("delivery", "cancel"):
            continue
        times = deliveries if event.kind == "delivery" else cancellations
        times[event.line_id] = min(times.get(event.line_id, event.occurred_at), event.occurred_at)
    return {
        line
        for line, at in cancellations.items()
        if line not in deliveries or at <= deliveries[line]
    }


class OutcomeBuilder:
    def __init__(self, buffer: timedelta = timedelta(days=2)):
        if buffer < timedelta():
            raise ValueError("negative buffer")
        self.buffer = buffer

    def build_as_of(self, events: list[OrderEvent], as_of: datetime) -> list[Outcome]:
        by_line = defaultdict(list)
        parent = {}
        sizes = defaultdict(set)
        known = observed(events, as_of)
        cancelled = cancelled_before_delivery(known)
        for e in known:
            by_line[e.line_id].append(e)
            if e.exchange_parent_id:
                parent[e.line_id] = e.exchange_parent_id
                if e.kind == "exchange":
                    by_line[e.exchange_parent_id].append(e)
            if e.kind == "purchase" and e.order_id and e.style_id:
                sizes[e.order_id, e.style_id].add(e.sku)
        result = []
        for line, group in by_line.items():
            own = [e for e in group if e.line_id == line]
            deliveries = [e for e in own if e.kind == "delivery"]
            if not deliveries or line in cancelled:
                continue
            delivery = deliveries[0]
            if len({e.sku for e in own}) != 1:
                raise ValueError("changed sku")
            ends = max(
                d.occurred_at + timedelta(days=d.window_days) + self.buffer for d in deliveries
            )
            mature = max(ends, max(e.received for e in group), max(e.occurred_at for e in group))
            if mature > as_of:
                continue
            opened = 0
            reasons = Counter()
            ratings = {}
            children = []
            for e in group:
                if e.occurred_at < delivery.occurred_at:
                    continue
                if e.kind == "open":
                    opened += e.quantity
                if e.kind == "feedback" and e.line_id == line:
                    ratings.update(e.ratings)
                exchange = e.kind == "exchange" and e.exchange_parent_id == line
                if e.kind in ("return", "close") or exchange:
                    opened = max(0, opened - e.quantity)
                if e.kind == "return" or exchange:
                    reasons[e.reason or "unknown"] += e.quantity
                if exchange:
                    children.append(e.line_id)
            delivered = sum(d.quantity for d in deliveries)
            if opened or sum(reasons.values()) > delivered:
                continue
            root = line
            seen = set()
            while root in parent:
                if root in seen:
                    raise ValueError("exchange cycle")
                seen.add(root)
                root = parent[root]
            decision = next((x.decision_id for x in own if x.decision_id), None)
            multiple = any(
                len(sizes[x.order_id, x.style_id]) > 1 for x in own if x.order_id and x.style_id
            )
            result.append(
                Outcome(
                    line,
                    delivery.sku,
                    decision,
                    root,
                    delivered,
                    reasons["size"],
                    reasons["unknown"],
                    dict(reasons),
                    ratings,
                    tuple(children),
                    mature,
                    multiple,
                )
            )
        return result
