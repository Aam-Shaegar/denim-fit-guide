import hashlib
import json
from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from random import Random

from fit.domain.features import MAX_CANDIDATES, FeatureBuilder, Features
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
    new_customer: bool | None
    multiple: bool
    fitting: bool = False
    collection: bool | None = None
    request: str | None = None
    candidates: tuple[Features, ...] = ()
    synthetic_source: bool = False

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
        if (
            any(type(x) is not int for x in (self.delivered, self.size_returns, self.unknown))
            or not 1 <= self.delivered <= 10000
        ):
            raise ValueError("quantity")
        if not set(self.ratings) <= set(Zone) or any(
            type(x) is not bool for x in (self.multiple, self.fitting, self.synthetic_source)
        ):
            raise ValueError("label type")
        if any(x is not None and type(x) is not bool for x in (self.new_customer, self.collection)):
            raise ValueError("cohort")
        if self.candidates and (
            not self.request
            or self.features not in self.candidates
            or len(self.candidates) > MAX_CANDIDATES
            or len({v.sku for v in self.candidates}) != len(self.candidates)
            or any(
                (v.style, v.brand) != (self.features.style, self.features.brand)
                for v in self.candidates
            )
        ):
            raise ValueError("candidate snapshot")
        if not set(self.ratings.values()) <= {"tight", "fits", "loose"}:
            raise ValueError("label")


def snapshot(
    transactions: Transactions, worker: Actor, as_of: datetime, *, checked=False
) -> list[Example]:
    worker.allow("worker")
    rule = TrainingEligibility()
    with transactions(worker, consistent=True) as tx:
        if checked:
            tx.events.reconcile_daily()
            if tx.analysis.frozen():
                raise ValueError("experiment frozen")
            if not tx.events.current():
                raise ValueError("reconciliation pending")
        events = tx.events.until(as_of)
        captured = {
            (x["decision_id"], x["sku"]): x
            for x in tx.profiles.inputs()
            if rule.allows(x, x["captured_at"]) and x["captured_at"] <= as_of
        }
    outcomes = OutcomeBuilder().build_as_of(events, as_of)
    purchases = {}
    first_action = {}
    for event in events:
        if event.kind in ("purchase", "exchange", "delivery"):
            first_action[event.line_id] = min(
                first_action.get(event.line_id, event.occurred_at), event.occurred_at
            )
        if event.kind == "purchase":
            purchases[event.line_id] = event
    paired = {e.line_id for e in events if e.kind == "feedback" and e.voluntary_pair}
    grids = defaultdict(list)
    for (decision, _), row in captured.items():
        grids[decision].append(Features(**row["features"]))

    def code(value):
        return hashlib.sha256(f"{worker.shop}:{value}".encode()).hexdigest()

    examples = []
    for o in outcomes:
        row = captured.get((o.decision_id, o.sku))
        if not row or row["captured_at"] > first_action[o.line_id]:
            continue
        vector = Features(**row["features"])
        purchase = purchases.get(o.line_id)
        candidates = tuple(sorted(grids[o.decision_id], key=lambda x: x.sku))
        examples.append(
            Example(
                code(o.chain),
                row["captured_at"],
                o.mature_at,
                vector,
                o.ratings,
                o.delivered,
                o.size_returns,
                o.unknown,
                purchase.new_customer if purchase else None,
                o.multiple,
                o.line_id in paired,
                purchase.new_collection if purchase else None,
                code(o.decision_id),
                candidates if len(candidates) <= MAX_CANDIDATES else (),
            )
        )
    return sorted(examples, key=lambda r: (r.when, r.chain, r.features.sku))


def split(
    rows: list[Example],
    train_end: datetime,
    cal_end: datetime,
    test_end: datetime,
    holdout: set[str],
):
    if not train_end < cal_end < test_end:
        raise ValueError("cutoffs")
    links = {}

    def root(chain):
        trail = []
        while chain in links:
            trail.append(chain)
            chain = links[chain]
        for previous in trail:
            links[previous] = chain
        return chain

    requests = {}
    for row in rows:
        if row.request:
            first = requests.setdefault(row.request, row)
            if first.when != row.when or first.candidates != row.candidates:
                raise ValueError("request changed")
            a, b = root(row.chain), root(first.chain)
            if a != b:
                links[a] = b
    groups = defaultdict(list)
    for row in rows:
        groups[root(row.chain)].append(row)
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
        raw["candidates"] = tuple(Features(**x) for x in raw.get("candidates", []))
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
        choices = []
        for neighbor in (-1, 0, 1):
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
            choices.append(vector)
        for vector in choices[1:] if i % 11 == 0 else choices[1:2]:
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
                    style.endswith("-fresh"),
                    f"r-{i}",
                    tuple(choices),
                    True,
                )
            )
    return sorted(result, key=lambda r: r.when)
