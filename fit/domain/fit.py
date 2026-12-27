from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from enum import StrEnum
from typing import Literal, Protocol, Self


class Zone(StrEnum):
    WAIST = "waist"
    INSEAM = "inseam"
    HIP = "hip"
    RISE = "rise"


class Method(StrEnum):
    FLAT = "flat_v1"
    BODY = "body"
    GUIDE = "guide"


class SizeError(ValueError):
    pass


def millimetres(value: str | float | Decimal, unit: str) -> int:
    factor = {"mm": 1, "cm": 10, "in": Decimal("25.4")}.get(unit)
    if factor is None:
        raise SizeError("unit")
    try:
        length = Decimal(str(value))
    except InvalidOperation as error:
        raise SizeError("length") from error
    if not length.is_finite() or not 0 < length <= 2000:
        raise SizeError("length")
    rounded = int((length * factor).to_integral_value(rounding=ROUND_HALF_UP))
    if not 1 <= rounded <= 2000:
        raise SizeError("length")
    return rounded


@dataclass(frozen=True)
class VariantKey:
    shop: str
    style_id: str
    color: str
    batch: str
    size: str

    def __post_init__(self):
        if not all(
            x.strip() for x in (self.shop, self.style_id, self.color, self.batch, self.size)
        ):
            raise SizeError("missing_key")


@dataclass(frozen=True)
class Measurement:
    zone: Zone
    mm: int
    tolerance: int = 5
    method: Method = Method.FLAT
    source: str = "customer"

    def __post_init__(self):
        if not isinstance(self.zone, Zone) or not isinstance(self.method, Method):
            raise SizeError("method")
        if type(self.mm) is not int or not 1 <= self.mm <= 2000:
            raise SizeError("length")
        if type(self.tolerance) is not int or not 0 <= self.tolerance <= 50:
            raise SizeError("tolerance")
        if not self.source.strip():
            raise SizeError("source")


@dataclass(frozen=True)
class Garment:
    waist: Measurement
    inseam: Measurement
    hip: Measurement | None = None
    rise: Measurement | None = None
    cut: Literal["slim", "tapered", "straight", "wide"] = "straight"
    stretch: int | None = None

    def __post_init__(self):
        for zone in Zone:
            item = getattr(self, zone)
            if item is None and zone in (Zone.RISE, Zone.HIP):
                continue
            if not isinstance(item, Measurement) or item.zone != zone:
                raise SizeError("zone")
        if self.cut not in ("slim", "tapered", "straight", "wide"):
            raise SizeError("cut")
        if self.stretch is not None and (
            type(self.stretch) is not int or not 0 <= self.stretch <= 100
        ):
            raise SizeError("stretch")

    def comparable(self) -> bool:
        return all(not (m := getattr(self, z)) or m.method == Method.FLAT for z in Zone)


@dataclass(frozen=True)
class Variant:
    key: VariantKey
    sku: str
    brand: str
    garment: Garment
    scale: str = "W/L"
    region: str = "US"
    valid_from: date = date.min
    valid_until: date = date.max

    def __post_init__(self):
        if not all(x.strip() for x in (self.sku, self.brand, self.scale, self.region)):
            raise SizeError("missing_label")
        if self.valid_from >= self.valid_until:
            raise SizeError("interval")


@dataclass(frozen=True)
class Request:
    style_id: str
    reference: Garment
    preference: Literal["same", "looser", "closer"] = "same"
    allow_partial: bool = False

    def __post_init__(self):
        if (
            not self.style_id.strip()
            or self.preference not in ("same", "looser", "closer")
            or type(self.allow_partial) is not bool
        ):
            raise SizeError("request")


@dataclass(frozen=True)
class Difference:
    delta: int
    distance: int
    tolerance: int


def compare_zone(
    reference: Measurement, candidate: Measurement, target_shift: int = 0
) -> Difference:
    if (
        reference.zone != candidate.zone
        or reference.method != Method.FLAT
        or candidate.method != Method.FLAT
    ):
        raise SizeError("method")
    delta = candidate.mm - reference.mm
    return Difference(
        delta, max(0, abs(delta - target_shift) - candidate.tolerance), candidate.tolerance
    )


@dataclass(frozen=True)
class FitScore:
    sku: str
    fit: float
    risk: float

    def valid(self) -> bool:
        return isinstance(self.sku, str) and all(
            type(x) in (float, int) and 0 <= x <= 1 for x in (self.fit, self.risk)
        )


class Rankable(Protocol):
    @property
    def sku(self) -> str: ...
    @property
    def loss(self) -> int: ...
    def indistinguishable(self, other: Self) -> bool: ...


def weighted_distance(zone: str, distance: int) -> int:
    return distance * (2 if zone in (Zone.WAIST, Zone.HIP) else 1)


@dataclass(frozen=True)
class Compared:
    item: Variant
    zones: dict[Zone, Difference]

    @property
    def sku(self) -> str:
        return self.item.sku

    @property
    def loss(self) -> int:
        return sum(weighted_distance(z, d.distance) for z, d in self.zones.items())

    def indistinguishable(self, other: Compared) -> bool:
        a, b = self.item.garment, other.item.garment
        return (a.cut, a.stretch) == (b.cut, b.stretch) and indistinguishable(
            {z: d.delta for z, d in self.zones.items()},
            {z: d.tolerance for z, d in self.zones.items()},
            {z: d.delta for z, d in other.zones.items()},
            {z: d.tolerance for z, d in other.zones.items()},
        )


def indistinguishable(
    first: dict, first_tolerance: dict, second: dict, second_tolerance: dict
) -> bool:
    return first.keys() == second.keys() and all(
        abs(first[z] - second[z]) <= min(first_tolerance[z], second_tolerance[z]) for z in first
    )


@dataclass(frozen=True)
class Verdict:
    status: Literal["compare", "recommend", "need_input", "abstain"]
    candidates: tuple[Compared, ...] = ()
    reason: str | None = None
    winner: str | None = None
    required: str | None = None


class FitPolicy:
    version = "p3"
    min_fit = 0.60
    near_fit = 0.02

    def compare(self, req: Request, items: list[Variant], hip_shift: int = 0) -> list[Compared]:
        ref = req.reference
        if not ref.comparable():
            raise SizeError("reference_method")
        shift = {"same": 0, "looser": 10, "closer": -10}[req.preference]
        result = []
        for v in items:
            if v.key.style_id != req.style_id or not v.garment.comparable():
                continue
            zones = {}
            for z in Zone:
                src, dst = getattr(ref, z), getattr(v.garment, z)
                if src is None or dst is None:
                    continue
                offset = shift if z in (Zone.WAIST, Zone.HIP) else 0
                zones[z] = compare_zone(src, dst, offset + (hip_shift if z == Zone.HIP else 0))
            result.append(Compared(v, zones))
        return result

    @classmethod
    def model_priority(cls, score: FitScore, best: float, geometry_loss: int):
        if score.fit >= cls.min_fit and Decimal(str(best)) - Decimal(str(score.fit)) <= Decimal(
            str(cls.near_fit)
        ):
            return 0, score.risk, -score.fit, geometry_loss
        return 1, -score.fit, score.risk, geometry_loss

    @classmethod
    def shortlist[T: Rankable](
        cls, options: list[T], scores: dict[str, FitScore] | None
    ) -> tuple[tuple[T, ...], bool]:
        if not options:
            return (), False
        if scores:
            best = max(s.fit for s in scores.values())
            if best < cls.min_fit:
                return (), False
            ordered = sorted(
                options, key=lambda c: (cls.model_priority(scores[c.sku], best, c.loss), c.sku)
            )
        else:
            ordered = sorted(options, key=lambda c: (c.loss, c.sku))
        first = ordered[0]
        for other in ordered[1:]:
            if first.indistinguishable(other):
                return (first, other), True
        return tuple(ordered[:2]), False

    def decide(
        self, req: Request, options: list[Compared], scores: dict[str, FitScore] | None = None
    ) -> Verdict:
        if not options:
            return Verdict("abstain", reason="no_verified_grid")
        if (
            not req.allow_partial
            and not req.reference.hip
            and any(x.item.garment.cut != req.reference.cut and x.item.garment.hip for x in options)
        ):
            return Verdict("need_input", required="hip_flat_cm", reason="different_cut")
        top, tied = self.shortlist(options, scores)
        if not top:
            if (
                not req.reference.hip
                and not req.allow_partial
                and any(c.item.garment.hip for c in options)
            ):
                return Verdict("need_input", required="hip_flat_cm", reason="low_confidence")
            return Verdict("abstain", reason="low_confidence")
        if tied:
            return Verdict("compare", top, "within_tolerance")
        if scores:
            return Verdict("recommend", top, winner=top[0].item.sku)
        return Verdict("compare", top, "measurements")
