from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StrictBool, field_validator

from fit.domain.fit import Garment, Measurement, Request, Zone, millimetres


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    @field_validator("*")
    @classmethod
    def printable(cls, value):
        if isinstance(value, str) and not value.isprintable():
            raise ValueError("control_character")
        return value


type Identifier = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_.-]{1,80}$")]
type Length = Annotated[float, Field(gt=0, le=200, strict=True)]


class SessionRequest(Input):
    owner: Identifier
    origin: str = Field(max_length=250)


class Session(BaseModel):
    session_id: str
    access_token: str
    expires_in: int
    role: str


class Reference(Input):
    waist_flat_cm: Length
    inseam_cm: Length
    hip_flat_cm: Length | None = None
    rise_cm: Length | None = None
    cut: Literal["straight", "wide", "slim", "tapered"] = "straight"
    stretch: int | None = Field(None, ge=0, le=100, strict=True)
    unit: Literal["cm"] = "cm"

    def garment(self) -> Garment:
        def measure(z: Zone, value: float) -> Measurement:
            return Measurement(z, millimetres(value, "cm"))

        return Garment(
            measure(Zone.WAIST, self.waist_flat_cm),
            measure(Zone.INSEAM, self.inseam_cm),
            measure(Zone.HIP, self.hip_flat_cm) if self.hip_flat_cm else None,
            measure(Zone.RISE, self.rise_cm) if self.rise_cm else None,
            self.cut,
            self.stretch,
        )


class Measurements(Input):
    style_id: Identifier
    reference: Reference
    preference: Literal["same", "looser", "closer"] = "same"
    allow_partial: StrictBool = False

    def request(self) -> Request:
        return Request(self.style_id, self.reference.garment(), self.preference, self.allow_partial)


class Recommendation(Measurements):
    session_id: Identifier


class Candidate(BaseModel):
    sku: str
    size: str
    batch: str
    source: str
    cut: str
    stretch: int | None
    tolerance_cm: dict[str, float]
    waist_delta_cm: float
    inseam_delta_cm: float
    hip_delta_cm: float | None = None
    rise_delta_cm: float | None = None


class Decision(BaseModel):
    decision_id: str
    method: Literal["measurements", "model"]
    candidates: list[Candidate]
    unknown: list[str]
    catalog_version: str | None
    policy_version: str
    model_version: str | None
    fallback: str | None
    reason: str | None = None
    selected_sku: str | None = None
    required_measurement: str | None = None


class Compare(Decision):
    status: Literal["compare"]
    candidates: list[Candidate] = Field(min_length=1, max_length=2)
    selected_sku: None = None


class RecommendResult(Decision):
    status: Literal["recommend"]
    selected_sku: str
    model_version: str
    candidates: list[Candidate] = Field(min_length=1, max_length=2)


class NeedInput(Decision):
    status: Literal["need_input"]
    required_measurement: str


class Abstain(Decision):
    status: Literal["abstain"]
    reason: str


Result = Annotated[Compare | RecommendResult | NeedInput | Abstain, Field(discriminator="status")]


class Stock(Input):
    quantity: int = Field(ge=0, le=1000000, strict=True)
    observed_at: AwareDatetime
