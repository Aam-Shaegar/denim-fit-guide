from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import Body, Depends, FastAPI, Query
from pydantic import Field, StrictBool, field_validator

from fit.domain.fit import SizeError
from fit.service.access import Access
from fit.service.cases import ImportCatalog
from fit.service.people import People, QualityPage
from fit.service.ports import Actor, Conflict
from fit.transport.schema import Identifier, Input, Reference, Session, SessionRequest
from fit.transport.views import (
    Deletion,
    Diagnostic,
    Profile,
    Quality,
    Saved,
    Settings,
    TaskNumber,
    Upload,
)


class StaffLogin(SessionRequest):
    code: str = Field(pattern=r"^[0-9]{6}$")


class Consent(Input):
    store: StrictBool
    history: StrictBool = False
    training: StrictBool = False


class Item(Input):
    id: Identifier | None = None
    revision: int = Field(0, ge=0)
    label: str = Field(min_length=1, max_length=64, pattern=r"\S")
    reference: Reference


class Setting(Input):
    revision: int = Field(ge=1)
    enabled: StrictBool
    integration_enabled: StrictBool
    retention_days: int = Field(ge=1, le=365)


class Domain(Input):
    origin: str = Field(
        pattern=r"^https://[a-z0-9][a-z0-9.-]*[a-z0-9](?::[0-9]{1,5})?$", max_length=250
    )
    active: StrictBool

    @field_validator("origin")
    @classmethod
    def valid_origin(cls, origin: str) -> str:
        address = urlsplit(origin)
        if not address.hostname or address.port == 0:
            raise ValueError("storefront")
        if any(
            not label or len(label) > 63 or label.startswith("-") or label.endswith("-")
            for label in address.hostname.split(".")
        ):
            raise ValueError("domain")
        return origin


class Grant(Input):
    owner: Identifier
    role: Literal["admin", "technologist", "support", "manager", "analyst"] | None


type PageNumber = Annotated[int, Field(ge=1, le=1_000_000)]


class QueueRequest(Input):
    batch: str | None = Field(None, min_length=1, max_length=100)
    sku: Identifier | None = None
    issue_page: PageNumber = 1
    item_page: PageNumber = 1
    job_page: PageNumber = 1


class Task(Input):
    batch: str = Field(min_length=1, max_length=100)
    problem: Literal["returns", "measurements", "missing"]


class Verification(Input):
    version: Identifier
    checked: StrictBool


class Isolation(Input):
    batch: str = Field(min_length=1, max_length=100)
    active: StrictBool


def register_people(app: FastAPI, access: Access, visitor, merchant, imports: ImportCatalog):
    people = People(access.transactions)
    Logged = Annotated[Actor, Depends(visitor)]

    @app.post("/v1/staff/sessions", response_model=Session)
    def staff(payload: StaffLogin, actor: Annotated[Actor, Depends(merchant)]):
        return access.staff(actor, payload.owner, payload.origin, payload.code)

    @app.get("/v1/profile", response_model=Profile)
    def profile(actor: Logged):
        return people.profile(actor)

    @app.put("/v1/profile/consent", response_model=Profile)
    def consent(payload: Consent, actor: Logged):
        people.consent(actor, payload.store, payload.history, payload.training)
        return people.profile(actor)

    @app.put("/v1/profile/items", response_model=Saved)
    def save(payload: Item, actor: Logged):
        if bool(payload.id) != bool(payload.revision):
            raise SizeError("revision")
        return {
            "id": people.save(
                actor, payload.id, payload.revision, payload.label, payload.reference.garment()
            )
        }

    @app.delete("/v1/profile", status_code=202, response_model=Deletion)
    def delete(actor: Logged):
        people.delete(actor)
        return {"accepted": True}

    @app.get("/v1/support/{decision_id}", response_model=Diagnostic)
    def diagnostic(decision_id: Identifier, actor: Logged):
        return people.diagnostic(actor, decision_id)

    @app.get("/v1/admin", response_model=Settings)
    def admin(actor: Logged):
        return people.settings(actor)

    @app.put("/v1/admin/settings", response_model=Settings)
    def configure(payload: Setting, actor: Logged):
        people.configure(
            actor,
            payload.revision,
            payload.enabled,
            payload.integration_enabled,
            payload.retention_days,
        )
        return people.settings(actor)

    @app.put("/v1/admin/staff", response_model=Settings)
    def grant(payload: Grant, actor: Logged):
        people.role(actor, payload.owner, payload.role)
        return people.settings(actor)

    @app.put("/v1/admin/domains", response_model=Settings)
    def domain(payload: Domain, actor: Logged):
        if not payload.active and access.shops[actor.shop].office_origin == payload.origin:
            raise Conflict("office_domain")
        people.domain(actor, payload.origin, payload.active)
        return people.settings(actor)

    @app.get("/v1/quality", response_model=Quality)
    def tasks(actor: Logged, filters: Annotated[QueueRequest, Query()]):
        return people.queue(actor, QualityPage(**filters.model_dump()))

    @app.post("/v1/quality/imports", status_code=202, response_model=Upload)
    def quality_import(
        actor: Logged,
        content: Annotated[bytes, Body(media_type="text/csv", min_length=1, max_length=5_000_000)],
    ):
        actor.allow("technologist")
        return {"job_id": imports.execute(actor, content)}

    @app.post("/v1/quality/tasks", response_model=TaskNumber)
    def task(payload: Task, actor: Logged):
        return {"id": people.task(actor, payload.batch, payload.problem)}

    @app.post("/v1/quality/tasks/{identity}/verify", response_model=Quality)
    def verify(identity: int, payload: Verification, actor: Logged):
        people.inspect(actor, identity, payload.version, payload.checked)
        return people.queue(actor)

    @app.put("/v1/quality/quarantine", response_model=Quality)
    def quarantine(payload: Isolation, actor: Logged):
        people.isolate(actor, payload.batch, payload.active)
        return people.queue(actor)
