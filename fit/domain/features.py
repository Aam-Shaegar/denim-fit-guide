from dataclasses import dataclass
from math import isfinite

from fit.domain.fit import Compared, Request, Zone, indistinguishable, weighted_distance

SCHEMA = "jeans-1"
MAX_CANDIDATES = 200
CROPS = ("slim", "tapered", "straight", "wide", "other")


@dataclass(frozen=True)
class Features:
    sku: str
    brand: str
    style: str
    size: str
    delta: dict[str, int]
    tolerance: dict[str, int]
    preference: int
    cut: int
    reference_cut: int
    stretch: int
    reference_stretch: int
    hip_shift: int

    def __post_init__(self):
        if any(
            not isinstance(x, str) or not x.strip() or len(x) > 100
            for x in (self.sku, self.brand, self.style, self.size)
        ):
            raise ValueError("identity")
        if any(
            type(x) is not int
            for x in (self.preference, self.cut, self.reference_cut, self.hip_shift)
        ):
            raise ValueError("feature type")
        if (
            not {"waist", "inseam"} <= set(self.delta) <= set(Zone)
            or self.delta.keys() != self.tolerance.keys()
        ):
            raise ValueError("zones")
        if not all(type(v) is int and abs(v) <= 2000 for v in self.delta.values()):
            raise ValueError("deltas")
        if not all(type(v) is int and 0 <= v <= 50 for v in self.tolerance.values()):
            raise ValueError("tolerance")
        if self.cut not in range(len(CROPS)) or self.reference_cut not in range(len(CROPS)):
            raise ValueError("cut")
        if self.preference not in (-10, 0, 10) or self.hip_shift not in (-10, 0, 10):
            raise ValueError("preference")
        if not all(
            type(v) is int and -1 <= v <= 100 for v in (self.stretch, self.reference_stretch)
        ):
            raise ValueError("stretch")

    def adjusted(self, zone: str) -> int:
        shift = self.preference if zone in ("waist", "hip") else 0
        return self.delta[zone] - shift - (self.hip_shift if zone == "hip" else 0)

    @property
    def loss(self) -> int:
        return sum(
            weighted_distance(z, max(0, abs(self.adjusted(z)) - self.tolerance[z]))
            for z in self.delta
        )

    def indistinguishable(self, other: Features) -> bool:
        return (self.cut, self.stretch) == (other.cut, other.stretch) and indistinguishable(
            self.delta, self.tolerance, other.delta, other.tolerance
        )

    def inputs(self, prior: float) -> list[float]:
        if not isfinite(prior) or not 0 <= prior <= 1:
            raise ValueError("prior")
        values = []
        for z in Zone:
            values.extend([self.delta.get(z, 0), self.tolerance.get(z, 0), int(z in self.delta)])
        return [
            *values,
            self.preference,
            self.cut,
            self.reference_cut,
            self.stretch,
            self.reference_stretch,
            self.hip_shift,
            prior,
        ]

    def by_zone(self, zone: str, prior: float) -> list[float]:
        return [
            *self.inputs(prior),
            list(Zone).index(Zone(zone)),
            self.adjusted(zone),
            self.tolerance[zone],
        ]


class FeatureBuilder:
    def build(self, request: Request, item: Compared, hip_shift: int = 0) -> Features:
        candidate = item.item
        ref = request.reference
        pair = candidate.garment
        return Features(
            candidate.sku,
            candidate.brand,
            candidate.key.style_id,
            candidate.key.size,
            {k.value: v.delta for k, v in item.zones.items()},
            {k.value: v.tolerance for k, v in item.zones.items()},
            {"looser": 10, "closer": -10, "same": 0}[request.preference],
            CROPS.index(pair.cut),
            CROPS.index(ref.cut),
            pair.stretch if pair.stretch is not None else -1,
            ref.stretch if ref.stretch is not None else -1,
            hip_shift,
        )
