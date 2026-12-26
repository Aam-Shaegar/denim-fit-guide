import csv
import io
from typing import Annotated

from fastapi import Depends, FastAPI, Response
from pydantic import BaseModel, Field

from fit.service.access import Access
from fit.service.analytics import Analytics
from fit.service.ports import Actor, Forbidden, Missing
from fit.transport.schema import Identifier, Input


class Plan(Input):
    code: Identifier
    sd: float = Field(gt=0, le=1_000_000_000)
    minimum_effect: float = Field(ge=0.01, le=1_000_000)
    conversion_guard: float = Field(ge=0, le=1)
    cost_kopecks: int = Field(ge=0, le=1_000_000_000)


class Visit(BaseModel):
    enabled: bool
    visit_id: str | None


class Started(BaseModel):
    code: str
    required_per_arm: int


class Arm(BaseModel):
    visitors: int
    opened: int
    converted: int
    conversion: float | None
    margin: float
    profit_per_visitor: float | None
    size_rate: float | None
    size_ci: tuple[float, float]
    delivered: int
    unknown_rate: float | None
    multiple: int


class Experiment(BaseModel):
    code: str
    state: str
    arms: dict[str, Arm]
    gain: float | None
    ci: tuple[float, float] | None
    plan: int
    pending: int
    preliminary: bool
    holds: list[str]
    eligible_for_review: bool
    versions: dict[str, str | None]


class Economics(BaseModel):
    current: bool
    experiment: Experiment | None


class Batch(BaseModel):
    brand: str
    style: str
    batch: str
    delivered: int
    size_returns: int
    rate: float
    ci: tuple[float, float]
    unknown: int
    alert: bool


class MapReport(BaseModel):
    current: bool
    batches: list[Batch]


def register_analytics(app: FastAPI, access: Access, visitor):
    Logged = Annotated[Actor, Depends(visitor)]
    analytics = Analytics(access.transactions)

    @app.post("/v1/visits", response_model=Visit)
    def visit(actor: Logged):
        return analytics.visit(actor)

    @app.post("/v1/visits/open", status_code=204)
    def opened(actor: Logged):
        analytics.open(actor)
        return Response(status_code=204)

    @app.post("/v1/experiments", response_model=Started)
    def begin(actor: Logged, payload: Plan):
        return analytics.start(
            actor,
            payload.code,
            payload.sd,
            payload.minimum_effect,
            payload.conversion_guard,
            payload.cost_kopecks,
        )

    @app.post("/v1/experiments/{code}/stop", status_code=204)
    def finish(actor: Logged, code: Identifier):
        analytics.stop(actor, code)
        return Response(status_code=204)

    @app.get("/v1/analytics", response_model=Economics | MapReport)
    def summary(actor: Logged):
        return analytics.summary(actor)

    @app.get(
        "/v1/analytics.csv", response_class=Response, responses={200: {"content": {"text/csv": {}}}}
    )
    def download(actor: Logged):
        actor.allow("analyst")
        experiment = analytics.summary(actor)["experiment"]
        if not experiment:
            raise Missing("experiment")
        if experiment["preliminary"]:
            raise Forbidden("preliminary")
        target = io.StringIO()
        data = experiment["arms"]
        writer = csv.DictWriter(target, ["arm", *data["control"]], delimiter=";")
        writer.writeheader()
        for arm, values in data.items():
            writer.writerow({"arm": arm, **values})
        return Response(
            target.getvalue().encode("utf-8-sig"),
            media_type="text/csv",
            headers={"Content-Disposition": "attachment; filename=experiment.csv"},
        )
