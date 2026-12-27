import hashlib
import json
from collections.abc import Callable
from dataclasses import asdict, replace
from uuid import uuid4

from fit.domain.experiment import group
from fit.domain.features import FeatureBuilder
from fit.domain.fit import Compared, FitPolicy, Request, Verdict
from fit.domain.outcomes import OrderEvent
from fit.service.access import require_integration
from fit.service.ports import Actor, BlobStore, FitScorer, Forbidden, Transactions, Unit
from fit.service.rollout import evaluate


def fingerprint(obj: dict) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()


def candidate(option: Compared) -> dict:
    item = option.item
    return {
        "sku": item.sku,
        "size": item.key.size,
        "batch": item.key.batch,
        "source": item.garment.waist.source,
        "cut": item.garment.cut,
        "stretch": item.garment.stretch,
        "tolerance_cm": {z.value: d.tolerance / 10 for z, d in option.zones.items()},
        **{f"{z}_delta_cm": d.delta / 10 for z, d in option.zones.items()},
    }


def decision_id() -> str:
    return "d_" + uuid4().hex


def response_for(
    verdict: Verdict,
    identity: str,
    catalog: str | None,
    version: str | None = None,
    fallback: str | None = None,
):
    candidates = [candidate(c) for c in verdict.candidates]
    return {
        "decision_id": identity,
        "status": verdict.status,
        "method": "model" if version else "measurements",
        "candidates": candidates,
        "unknown": [
            z + "_fit" for z in ("hip", "rise") if any(z + "_delta_cm" not in c for c in candidates)
        ],
        "catalog_version": catalog,
        "policy_version": FitPolicy.version,
        "model_version": version,
        "reason": verdict.reason,
        "fallback": fallback,
        "selected_sku": verdict.winner,
        "required_measurement": verdict.required,
    }


def compare_only(tx: Unit, req: Request, identity: str):
    snap = tx.catalog.snapshot(req.style_id)
    policy = FitPolicy()
    verdict = policy.decide(req, policy.compare(req, snap.items))
    return response_for(verdict, identity, snap.version)


class Recommend:
    def __init__(
        self,
        transactions: Transactions,
        scorers: dict[str, FitScorer] | None = None,
        identify: Callable[[], str] = decision_id,
    ):
        self.transactions = transactions
        self.scorers = scorers or {}
        self.identify = identify
        self.policy = FitPolicy()

    def execute(self, actor: Actor, key: str, req: Request) -> dict:
        actor.allow("shopper")
        with self.transactions(actor) as tx:
            saved = tx.decisions.claim(key, fingerprint(asdict(req)))
            if saved is not None:
                return saved
            plan = tx.analysis.plan(True)
            if plan:
                visitor, arm = group(plan["salt"], actor.owner)
                if arm != "widget":
                    raise Forbidden("control")
                tx.analysis.opened(plan["code"], visitor)
                if plan["policy_version"] != self.policy.version:
                    raise Forbidden("frozen_policy")
            snap = tx.catalog.snapshot(req.style_id)
            previous = tx.decisions.hip_rating() if req.reference.hip else None
            shift = {"tight": 10, "loose": -10}.get(previous, 0)
            options = self.policy.compare(req, snap.items, shift)
            vectors = [FeatureBuilder().build(req, c, shift) for c in options]
            scores = None
            trial = None
            version = None
            fallback = None
            release = tx.decisions.release()
            verdict = self.policy.decide(req, options)
            if (
                release
                and vectors
                and vectors[0].brand in release.brands
                and all(v.brand == vectors[0].brand for v in vectors)
            ):
                scores, trial = evaluate(actor, release, self.scorers.get(actor.shop), vectors)
                if scores:
                    proposed = self.policy.decide(req, options, scores)
                    same = None
                    if verdict.candidates and proposed.candidates:
                        same = verdict.candidates[0].sku == proposed.candidates[0].sku
                    trial = replace(
                        trial,
                        same_first=same,
                        proposed_status=proposed.status,
                        proposed_sku=proposed.winner,
                    )
                    if trial.shown:
                        verdict = proposed
                        version = release.version
                elif release.show(actor):
                    fallback = trial.failure
            response = response_for(verdict, self.identify(), snap.version, version, fallback)
            tx.decisions.complete(key, response)
            if trial:
                tx.decisions.record_trial(response["decision_id"], trial)
            if vectors:
                tx.decisions.capture(response["decision_id"], vectors, scores)
            return response


class ImportCatalog:
    def __init__(self, transactions: Transactions, store: BlobStore):
        self.transactions = transactions
        self.store = store

    def execute(self, actor: Actor, content: bytes) -> str:
        actor.allow("integration", "technologist")
        digest = hashlib.sha256(content).hexdigest()
        key = f"{actor.shop}/incoming/{digest}"
        self.store.put(key, content)
        with self.transactions(actor) as tx:
            if actor.role == "integration":
                require_integration(tx.sessions)
            return tx.catalog.enqueue(digest, key)


class RecordOrderEvent:
    def __init__(self, transactions: Transactions):
        self.transactions = transactions

    def execute(self, actor: Actor, event: OrderEvent) -> bool:
        actor.allow("integration")
        with self.transactions(actor) as tx:
            require_integration(tx.sessions)
            return tx.events.record(event)


def select(transactions: Transactions, actor: Actor, sku: str) -> bool:
    actor.allow("shopper")
    with transactions(actor) as tx:
        return tx.stock.check(sku) > 0


def stock_update(transactions: Transactions, actor: Actor, sku: str, quantity: int, observed_at):
    actor.allow("integration")
    with transactions(actor) as tx:
        require_integration(tx.sessions)
        tx.stock.update(sku, quantity, observed_at)


def grid_info(transactions: Transactions, actor: Actor, style: str) -> dict:
    actor.allow("shopper", "technologist")
    with transactions(actor) as tx:
        snap = tx.catalog.snapshot(style)
    return {
        "catalog_version": snap.version,
        "items": [asdict(v) for v in snap.items if v.garment.comparable()],
    }
