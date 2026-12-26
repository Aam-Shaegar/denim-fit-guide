import json
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from random import Random

from fit.domain.features import FeatureBuilder, Features
from fit.domain.fit import FitPolicy, Garment, Measurement, Request, Variant, VariantKey, Zone
from fit.domain.outcomes import OutcomeBuilder
from fit.service.people import TrainingEligibility
from fit.service.ports import Actor, Transactions


@dataclass(frozen=True)
class Example:
    chain: str
    when: datetime
    mature: datetime
    features: Features
    ratings: dict[str, str]
    delivered: int
    size_returns: int
    unknown: int
    new_customer: bool
    multiple: bool
    fitting: bool = False

    def __post_init__(self):
        if (
            not self.chain
            or not self.when.tzinfo
            or not self.mature.tzinfo
            or self.when > self.mature
        ):
            raise ValueError("time")
        if (
            not 0 <= self.size_returns <= self.delivered - self.unknown
            or not 0 <= self.unknown <= self.delivered
        ):
            raise ValueError("count")
        if not set(self.ratings.values()) <= {"tight", "fits", "loose"}:
            raise ValueError("label")


def snapshot(transactions: Transactions, worker: Actor, as_of: datetime) -> list[Example]:
    worker.allow("worker")
    rule = TrainingEligibility()
    with transactions(worker) as tx:
        outcomes = OutcomeBuilder().build_as_of(tx.events.until(as_of), as_of)
        captured = {
            (x["decision_id"], x["sku"]): x
            for x in tx.profiles.inputs()
            if rule.allows(x, x["captured_at"]) and x["captured_at"] <= as_of
        }
    examples = []
    for o in outcomes:
        row = captured.get((o.decision_id, o.sku))
        if not row or row["captured_at"] > o.mature_at:
            continue
        vector = Features(**row["features"])
        examples.append(
            Example(
                o.chain,
                row["captured_at"],
                o.mature_at,
                vector,
                o.ratings,
                o.delivered,
                o.size_returns,
                o.unknown,
                not vector.hip_shift,
                o.multiple,
            )
        )
    return examples


def split(
    rows: list[Example],
    train_end: datetime,
    cal_end: datetime,
    test_end: datetime,
    holdout: set[str],
):
    if not train_end < cal_end < test_end:
        raise ValueError("cutoffs")
    groups = {}
    for row in rows:
        groups.setdefault(row.chain, []).append(row)
    result = {"train": [], "calibration": [], "test": [], "excluded": []}
    for group in groups.values():
        start = min(x.when for x in group)
        close = max(x.mature for x in group)
        withheld = any(x.features.brand in holdout for x in group)
        if close < train_end and not withheld:
            part = "train"
        elif train_end <= start and close < cal_end and not withheld:
            part = "calibration"
        elif cal_end <= start and close <= test_end:
            part = "test"
        else:
            part = "excluded"
        result[part].extend(group)
    return result


def dumps(rows: list[Example]) -> bytes:
    return (
        "\n".join(json.dumps(asdict(r), sort_keys=True, default=str) for r in rows) + "\n"
    ).encode()


def read(path: Path) -> list[Example]:
    rows = []
    for line in path.read_text().splitlines():
        raw = json.loads(line)
        for k in ("when", "mature"):
            raw[k] = datetime.fromisoformat(raw[k])
        rows.append(Example(**(raw | {"features": Features(**raw["features"])})))
    return rows


START = datetime(2024, 1, 1, tzinfo=UTC)
CUTS = tuple(START + timedelta(days=n) for n in (180, 270, 380))


def synthetic(count: int = 6000, seed: int = 410) -> list[Example]:
    rng = Random(seed)
    policy = FitPolicy()
    builder = FeatureBuilder()
    result = []
    zones = list(Zone)

    def garment(lengths, cut, stretch):
        return Garment(
            *(Measurement(z, x) for z, x in zip(zones, lengths, strict=True)),
            cut=cut,
            stretch=stretch,
        )

    for i in range(count):
        day = rng.randrange(355)
        when = START + timedelta(days=day, minutes=i % 1400)
        brand = rng.choice(["A", "B", "B", "C", "D", "E", "Z"])
        style = brand + ("-fresh" if day >= 300 and i % 2 else "-" + str(i % 12))
        sizes = [26, 27, 28, 29, 30, 31, 32, 34, 36, 38]
        size = rng.choice(sizes[1:-1] if i % 7 else sizes)
        cut = rng.choice(["slim", "straight", "wide", "tapered"])
        other = cut if i % 4 else rng.choice(["wide", "slim"])
        stretch = rng.choice([0, 2, 4, 8])
        ref = garment([390, 810, 490, 270], other, 2)
        req = Request(style, ref, rng.choice(["same", "same", "same", "closer", "looser"]))
        waist = round(rng.gauss(0, 14))
        offsets = [
            waist,
            round(rng.gauss(0, 12)),
            waist + round(rng.gauss(0, 10)),
            round(rng.gauss(0, 9)),
        ]
        shift = rng.choice([10, -10]) if i % 3 == 0 else 0
        for neighbor in range(2 if i % 11 == 0 else 1):
            variant = Variant(
                VariantKey("lab", style, "blue", "b", "W" + str(size + neighbor)),
                f"{style}-{size + neighbor}",
                brand,
                garment(
                    [
                        v + x + (neighbor * 20 if k in (0, 2) else 0)
                        for k, (v, x) in enumerate(zip([390, 810, 490, 270], offsets, strict=True))
                    ],
                    cut,
                    stretch,
                ),
            )
            compared = policy.compare(req, [variant], shift)[0]
            vector = builder.build(req, compared, shift)
            ratings = {}
            mismatch = 0
            for z in zones:
                width = z in ("hip", "waist")
                bias = (stretch - 2) * 1.6 if width else 0
                bias += (vector.cut - vector.reference_cut) * 3 if z == "hip" else 0
                noise = rng.gauss(0, 5 if width else 6)
                limit = 12 if width else 16
                felt = vector.adjusted(z) + bias + noise
                label = "tight" if felt < -limit else "loose" if felt > limit else "fits"
                mismatch += int(label != "fits")
                if rng.random() < 0.78:
                    ratings[z.value] = label
            returned = int(rng.random() < min(0.85, 0.035 + 0.16 * mismatch))
            unknown = int(not returned and rng.random() < 0.025)
            result.append(
                Example(
                    f"chain-{i}",
                    when,
                    when + timedelta(days=16 + rng.randrange(5)),
                    vector,
                    ratings,
                    1,
                    returned,
                    unknown,
                    not shift,
                    i % 9 == 0,
                    i % 11 == 0,
                )
            )
    return sorted(result, key=lambda r: r.when)
