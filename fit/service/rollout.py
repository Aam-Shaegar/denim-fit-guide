from dataclasses import dataclass
from hashlib import sha256
from time import perf_counter

from fit.domain.features import MAX_CANDIDATES, Features
from fit.domain.fit import FitScore
from fit.service.ports import Actor, FitScorer, Unavailable


@dataclass(frozen=True)
class Release:
    version: str
    mode: str
    brands: list[str]

    def show(self, actor: Actor) -> bool:
        if self.mode == "live":
            return True
        bucket = (
            int.from_bytes(sha256(f"{actor.shop}:{actor.owner}:canary".encode()).digest()[:8]) % 100
        )
        return self.mode == "canary" and bucket < 5


@dataclass(frozen=True)
class Trial:
    release: Release
    brand: str
    latency: float
    shown: bool
    same_first: bool | None
    failure: str | None
    proposed_status: str | None = None
    proposed_sku: str | None = None


def match_scores(rows: list[Features], scores: list[FitScore]) -> dict[str, FitScore]:
    by_sku = {s.sku: s for s in scores if s.valid()}
    if (
        len(rows) != len(scores)
        or len(by_sku) != len(scores)
        or set(by_sku) != {x.sku for x in rows}
    ):
        raise Unavailable("invalid_batch")
    return by_sku


def evaluate(
    actor: Actor,
    release: Release,
    scorer: FitScorer | None,
    features: list[Features],
):
    start = perf_counter()
    try:
        if len(features) > MAX_CANDIDATES:
            raise Unavailable("grid_limit")
        if not scorer:
            raise Unavailable("model_offline")
        prediction = scorer.score_batch(features, release.version)
        if prediction.version != release.version:
            raise Unavailable("incompatible")
        scores = match_scores(features, prediction.scores)
    except Unavailable as e:
        return None, Trial(
            release, features[0].brand, (perf_counter() - start) * 1000, False, None, str(e)
        )
    return scores, Trial(
        release, features[0].brand, (perf_counter() - start) * 1000, release.show(actor), None, None
    )
