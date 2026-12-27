from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel

from fit.domain.fit import Variant


class Failure(BaseModel):
    code: str


class Availability(BaseModel):
    available: bool


class Readiness(BaseModel):
    status: Literal["ready"]


class Upload(BaseModel):
    job_id: str


class Grid(BaseModel):
    catalog_version: str | None
    items: list[Variant]


class Permission(BaseModel):
    consent_at: datetime
    history: bool
    training: bool
    deleted_at: None


class SavedPair(BaseModel):
    id: str
    revision: int
    label: str
    waist_mm: int
    inseam_mm: int
    hip_mm: int | None
    rise_mm: int | None
    cut: Literal["straight", "wide", "slim", "tapered"]
    stretch: int | None


class Profile(BaseModel):
    consent: Permission | None
    items: list[SavedPair]


class Saved(BaseModel):
    id: str


class Deletion(BaseModel):
    accepted: bool


class Diagnostic(BaseModel):
    decision_id: str
    catalog_version: str | None
    policy_version: str
    model_version: str | None
    status: str
    method: str
    reason: str | None
    fallback: str | None
    created_at: datetime


class StaffMember(BaseModel):
    owner_id: str
    role: str


class Audit(BaseModel):
    occurred_at: datetime
    operator: str
    action: str
    target: str


class Settings(BaseModel):
    enabled: bool
    integration_enabled: bool
    revision: int
    retention_days: int
    domains: list[str]
    staff: list[StaffMember]
    audit: list[Audit]


class Issue(BaseModel):
    id: int
    batch: str | None
    row_number: int | None
    problem: str
    resolved_at: datetime | None
    checked_version: str | None


class Reading(BaseModel):
    version: str
    sku: str
    style_id: str
    size: str
    batch: str
    zone: str
    mm: int
    tolerance: int
    method: str
    source: str
    active: bool
    blocked: datetime | None


class ImportState(BaseModel):
    id: int
    state: Literal["pending", "running", "done", "failed"]
    result: str | None
    attempts: int


class Quality(BaseModel):
    issues: list[Issue]
    measurements: list[Reading]
    jobs: list[ImportState]
    more_issues: bool = False
    more_items: bool = False
    more_jobs: bool = False


class TaskNumber(BaseModel):
    id: int


class EventReceipt(BaseModel):
    created: bool


class Reconciled(BaseModel):
    day: date
    expected: int
    delivered: int
    complete: bool


class Source(BaseModel):
    last_complete: date | None
    delivery_gap: int
    incomplete_days: int
    current: bool
    pilot_ready: bool


class Usage(BaseModel):
    month: date
    visits: int
    comparisons: int
    recommendations: int
    successful: int
    prompts: int
    refusals: int
    ordered_units: int
    cancelled_units: int
    delivered_units: int


class Queue(BaseModel):
    pending: int
    running: int
    failed: int
    oldest_seconds: int


class ModelStats(BaseModel):
    attempts: int
    shown: int
    failures: int
    timeouts: int
    different_first: int
    total_ms: float
    p95_ms: float | None


class SizeWindow(BaseModel):
    size: str
    recent: int
    previous: int


class Process(BaseModel):
    since: datetime
    requests: int = 0
    http_2xx: int = 0
    http_3xx: int = 0
    http_4xx: int = 0
    http_5xx: int = 0
    over_300ms: int = 0
    server_ms: float = 0


class Health(BaseModel):
    source: Source
    usage: Usage
    queue: Queue
    model_24h: ModelStats
    sizes: list[SizeWindow]
    size_shift: float | None
    process: Process
