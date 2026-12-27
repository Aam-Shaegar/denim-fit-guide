import base64
from datetime import datetime
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Query
from pydantic import AwareDatetime, BaseModel, Field, StrictBool

from fit.domain.fit import SizeError
from fit.service.cases import ImportCatalog
from fit.service.inventory import Inventory
from fit.service.ports import Actor
from fit.transport.schema import Identifier, Input

type Version = Annotated[str, Field(pattern=r"^c[0-9]{1,14}$")]
type Cell = Annotated[str, Field(min_length=1, max_length=100)]


class Mapping(Input):
    columns: dict[Identifier, Cell] = Field(max_length=21)
    constants: dict[Identifier, Cell] = Field(max_length=21)


class SheetFile(Input):
    content: str = Field(min_length=4, max_length=4_600_000)

    def decode(self):
        try:
            return base64.b64decode(self.content, validate=True)
        except ValueError as exc:
            raise SizeError("file") from exc


class MappedFile(SheetFile):
    mapping: Mapping


class ConfirmedFile(MappedFile):
    receipt: str = Field(pattern=r"^[a-f0-9]{64}$")
    replace: StrictBool = False


class SheetInfo(BaseModel):
    headers: list[str]
    examples: list[list[str]]
    encoding: str
    delimiter: str
    count: int
    mapping: Mapping
    reused: bool


class SheetProblem(BaseModel):
    number: int
    batch: str
    reason: str


class CatalogChanges(BaseModel):
    base_version: Version | None
    existing_version: Version | None
    added: int
    retained: int
    removed: int
    removed_sample: list[str]
    stock_updates: int
    receipt: str


class SampleRow(BaseModel):
    sku: str
    style_id: str
    brand: str
    size: str
    waist_mm: int
    inseam_mm: int
    quantity: int | None


class SheetReview(BaseModel):
    count: int
    errors: int
    issues: list[SheetProblem]
    changes: CatalogChanges | None
    sample: list[SampleRow]


class Submitted(BaseModel):
    version: Version | None
    job_id: str | None


class Restore(Input):
    base: Version
    version: Version


class Adjustment(Input):
    sku: Identifier
    quantity: int = Field(strict=True, ge=0, le=1_000_000)
    previous: AwareDatetime | None


class StockChange(Input):
    version: Version
    updates: list[Adjustment] = Field(min_length=1, max_length=2000)


class CatalogItem(SampleRow):
    batch: str
    color: str
    observed_at: datetime | None
    state: Literal["active", "inactive", "method", "quarantine"]


class CatalogEntry(BaseModel):
    version: Version
    variants: int
    created_at: datetime


class Processing(BaseModel):
    job_id: str
    state: Literal["pending", "running", "done", "failed"]
    result: str | None
    created_at: datetime
    attempts: int
    stock_kept: int | None
    stock_applied: int | None


class Browse(BaseModel):
    version: Version | None
    total: int
    items: list[CatalogItem]
    versions: list[CatalogEntry]
    jobs: list[Processing]
    busy: bool
    experiment: bool


def register_inventory(app: FastAPI, imports: ImportCatalog, visitor):
    inventory = Inventory(imports)
    logged = Annotated[Actor, Depends(visitor)]

    @app.get("/v1/admin/catalog", response_model=Browse)
    def browse(
        actor: logged,
        search: Annotated[str, Query(max_length=100)] = "",
        page: Annotated[int, Query(ge=1, le=1_000_000)] = 1,
    ):
        if not search.isprintable():
            raise SizeError("search")
        return inventory.browse(actor, search.strip(), page)

    @app.post("/v1/admin/catalog/columns", response_model=SheetInfo)
    def columns(payload: SheetFile, actor: logged):
        return inventory.inspect(actor, payload.decode())

    @app.post("/v1/admin/catalog/preview", response_model=SheetReview)
    def review(payload: MappedFile, actor: logged):
        return inventory.preview(actor, payload.decode(), payload.mapping.model_dump())

    @app.post("/v1/admin/catalog/import", response_model=Submitted, status_code=202)
    def submit(payload: ConfirmedFile, actor: logged):
        return inventory.submit(
            actor, payload.decode(), payload.mapping.model_dump(), payload.receipt, payload.replace
        )

    @app.post("/v1/admin/catalog/restore", status_code=204)
    def restore(payload: Restore, actor: logged):
        inventory.restore(actor, payload.base, payload.version)

    @app.put("/v1/admin/catalog/stock", status_code=204)
    def adjustment(payload: StockChange, actor: logged):
        inventory.stock(actor, payload.version, [x.model_dump() for x in payload.updates])
