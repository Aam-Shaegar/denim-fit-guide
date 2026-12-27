from datetime import date
from typing import Annotated, Literal, Self

from fastapi import Depends, FastAPI, Header, Request
from pydantic import AwareDatetime, Field, StrictBool, model_validator

from fit.domain.outcomes import OrderEvent
from fit.service.access import Access
from fit.service.cases import RecordOrderEvent
from fit.service.events import Outcomes, verify
from fit.service.ports import Actor
from fit.transport.schema import Identifier, Input
from fit.transport.views import EventReceipt, Reconciled


class Event(Input):
    schema_version: Literal[1]
    event_id: Identifier
    line_id: Identifier
    sku: Identifier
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
    occurred_at: AwareDatetime
    quantity: int = Field(1, ge=1, le=10000, strict=True)
    decision_id: Identifier | None = None
    exchange_parent_id: Identifier | None = None
    reason: Literal["size", "color", "defect", "other", "unknown"] | None = None
    window_days: int = Field(14, ge=0, le=365)
    order_id: Identifier | None = None
    style_id: Identifier | None = None
    visit_id: Identifier | None = None
    margin_kopecks: int = Field(0, ge=-1_000_000_000, le=1_000_000_000, strict=True)
    ratings: dict[Literal["hip", "waist", "inseam", "rise"], Literal["tight", "fits", "loose"]] = (
        Field(default_factory=dict)
    )
    corrects: Identifier | None = None
    new_customer: StrictBool | None = None
    new_collection: StrictBool | None = None
    voluntary_pair: StrictBool = False

    @model_validator(mode="after")
    def shape(self) -> Self:
        if (
            any(x is not None for x in (self.new_customer, self.new_collection))
            and self.kind != "purchase"
        ):
            raise ValueError("cohort")
        if self.voluntary_pair and self.kind != "feedback":
            raise ValueError("pair")
        if bool(self.ratings) != (self.kind == "feedback"):
            raise ValueError("ratings")
        if bool(self.corrects) != (self.kind == "correct"):
            raise ValueError("corrects")
        if bool(self.exchange_parent_id) != (self.kind == "exchange"):
            raise ValueError("exchange")
        if self.exchange_parent_id == self.line_id:
            raise ValueError("parent")
        return self


class Reconcile(Input):
    day: date
    delivered: int = Field(ge=0, le=1_000_000_000)
    complete: StrictBool


def register_events(app: FastAPI, access: Access, merchant):
    use = RecordOrderEvent(access.transactions)
    outcomes = Outcomes(access.transactions)

    async def signed(
        req: Request,
        x_shop: Annotated[Identifier, Header()],
        x_timestamp: Annotated[int, Header()],
        x_signature: Annotated[str, Header()],
    ):
        return x_shop, x_timestamp, await req.body(), x_signature

    @app.post("/v1/events", response_model=EventReceipt)
    def record(req: Request, payload: Event, parts: Annotated[tuple, Depends(signed)]):
        actor = verify(access, *parts)
        req.state.shop = actor.shop
        created = use.execute(actor, OrderEvent(**payload.model_dump()))
        return {"created": created}

    @app.post("/v1/reconcile", response_model=Reconciled)
    def reconcile(payload: Reconcile, actor: Annotated[Actor, Depends(merchant)]):
        access.integration(actor)
        return outcomes.reconcile(actor, payload.day, payload.delivered, payload.complete)
