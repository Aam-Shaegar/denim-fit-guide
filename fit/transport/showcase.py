import base64
from datetime import datetime
from typing import Annotated, Literal, Self
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI
from pydantic import BaseModel, Field, StrictBool, field_validator, model_validator

from fit.service.access import Access
from fit.service.ports import Actor
from fit.service.showcase import Showcase
from fit.transport.people import Domain
from fit.transport.schema import Identifier, Input, Measurements, Result


class Logo(Input):
    width: int = Field(strict=True, ge=1, le=256)
    height: int = Field(strict=True, ge=1, le=96)
    pixels: str = Field(max_length=131072)

    @model_validator(mode="after")
    def check_pixels(self) -> Self:
        raw = base64.b64decode(self.pixels, validate=True)
        if (
            len(raw) != self.width * self.height * 4
            or base64.b64encode(raw).decode() != self.pixels
        ):
            raise ValueError("rgba")
        return self


class Theme(Input):
    name: str = Field(min_length=1, max_length=64)
    headline: str = Field(min_length=1, max_length=64)
    button: str = Field(min_length=1, max_length=40)
    intro: str = Field(min_length=1, max_length=200)
    accent: str = Field(pattern=r"^#[0-9a-fA-F]{6}$")
    rounded: int = Field(strict=True, ge=0, le=28)
    unit: Literal["cm", "in"]
    support_url: str | None = Field(None, max_length=400)
    privacy_url: str | None = Field(None, max_length=400)
    logo: Logo | None = None

    @field_validator("name", "headline", "button", "intro")
    @classmethod
    def clean(cls, value: str):
        if not value.strip() or value != value.strip():
            raise ValueError("text")
        return value

    @field_validator("support_url", "privacy_url")
    @classmethod
    def link(cls, value: str | None):
        if value is not None:
            url = urlsplit(value)
            if (
                not value.startswith("https://")
                or "\\" in value
                or any(c.isspace() for c in value)
                or url.query
            ):
                raise ValueError("link")
            Domain(origin="https://" + url.netloc, active=True)
        return value


class Revision(Input):
    revision: int = Field(ge=0, strict=True)


class Draft(Revision):
    theme: Theme


class Preview(Revision):
    query: Measurements


class PreviewResult(BaseModel):
    result: Result
    available: list[str]
    verified: bool


class Deployment(Revision):
    settings_revision: int = Field(ge=1, strict=True)
    action: Literal["publish", "pause", "resume", "rollback"]
    enable: StrictBool = False


class Inventory(BaseModel):
    variants: int
    styles: int
    in_stock: int
    example: str | None


class ConnectionReport(BaseModel):
    revision: int
    settings_revision: int
    catalog_version: str
    sites: dict[str, Literal["idle", "opened", "compared"]]


class ShowcaseState(BaseModel):
    settings_revision: int
    enabled: bool
    integration_enabled: bool
    catalog_version: str | None
    revision: int
    draft: Theme | None
    live: Theme | None
    previous: Theme | None
    published_at: datetime | None
    visible: bool
    tested_version: str | None
    tested_style: str | None
    verified: bool
    origin: str | None
    domains: list[str]
    inventory: Inventory
    experiment: bool


def register_showcase(app: FastAPI, access: Access, visitor):
    studio = Showcase(access)
    logged = Annotated[Actor, Depends(visitor)]

    @app.get("/v1/admin/showcase", response_model=ShowcaseState)
    def showcase(actor: logged):
        return studio.status(actor)

    @app.get("/v1/admin/showcase/connections", response_model=ConnectionReport)
    def connections(style_id: Identifier, actor: logged):
        return studio.connections(actor, style_id)

    @app.put("/v1/admin/showcase", response_model=ShowcaseState)
    def draft(payload: Draft, actor: logged):
        return studio.save(actor, payload.revision, payload.theme.model_dump())

    @app.post("/v1/admin/showcase/preview", response_model=PreviewResult)
    def preview(payload: Preview, actor: logged):
        return studio.preview(actor, payload.revision, payload.query.request())

    @app.post("/v1/admin/showcase/deploy", response_model=ShowcaseState)
    def deploy(payload: Deployment, actor: logged):
        return studio.deploy(
            actor, payload.revision, payload.settings_revision, payload.action, payload.enable
        )
