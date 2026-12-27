from typing import Protocol

from fit.domain.fit import Request
from fit.service.access import Access
from fit.service.cases import compare_only
from fit.service.embed import require_card
from fit.service.ports import Actor, Conflict, Unit


class ShowcaseRepository(Protocol):
    def state(self, lock: bool = False) -> dict: ...
    def origins(self) -> list[str]: ...
    def connections(self, style: str) -> dict[str, str]: ...
    def inventory(self) -> dict: ...
    def save(self, revision: int, draft: dict) -> None: ...
    def tested(self, revision: int, version: str, style: str, skus: list[str]) -> None: ...
    def publish(self, revision: int, live: dict) -> None: ...
    def visibility(self, revision: int, active: bool) -> None: ...
    def enable(self) -> None: ...


def current(tx: Unit, revision: int):
    state = tx.showcase.state(lock=True)
    if state["revision"] != revision:
        raise Conflict("revision")
    return state


def can_select(tx: Unit, state: dict) -> bool:
    if not state["tested_style"] or state["tested_version"] != state["catalog_version"]:
        return False
    snap = tx.catalog.snapshot(state["tested_style"])
    return any(
        item.sku in state["tested_skus"]
        and item.garment.comparable()
        and tx.stock.check(item.sku) > 0
        for item in snap.items
    )


class Showcase:
    def __init__(self, access: Access):
        self.access = access

    def summary(self, tx: Unit, actor: Actor):
        origin = self.access.shops[actor.shop].office_origin
        state = tx.showcase.state()
        state.update(
            origin=origin,
            domains=[site for site in tx.showcase.origins() if site != origin],
            inventory=tx.showcase.inventory(),
            experiment=tx.analysis.frozen(),
            verified=can_select(tx, state),
        )
        del state["tested_skus"]
        return state

    def status(self, actor: Actor):
        actor.allow("admin")
        with self.access.transactions(actor, consistent=True) as tx:
            return self.summary(tx, actor)

    def connections(self, actor: Actor, style: str):
        actor.allow("admin")
        with self.access.transactions(actor, consistent=True) as tx:
            state = tx.showcase.state()
            if not state["enabled"] or not state["visible"]:
                raise Conflict("unpublished")
            if tx.analysis.frozen():
                raise Conflict("experiment")
            require_card(tx, style)
            office = self.access.shops[actor.shop].office_origin
            observed = tx.showcase.connections(style)
            return {
                "revision": state["revision"],
                "settings_revision": state["settings_revision"],
                "catalog_version": state["catalog_version"],
                "sites": {
                    site: observed.get(site, "idle")
                    for site in tx.showcase.origins()
                    if site != office
                },
            }

    def save(self, actor: Actor, revision: int, draft: dict):
        actor.allow("admin")
        with self.access.transactions(actor) as tx:
            current(tx, revision)
            tx.showcase.save(revision, draft)
            tx.operations.audit("showcase_draft", str(revision + 1))
            return self.summary(tx, actor)

    def preview(self, actor: Actor, revision: int, req: Request):
        actor.allow("admin")
        with self.access.transactions(actor) as tx:
            state = current(tx, revision)
            result = compare_only(tx, req, "preview")
            available = [c["sku"] for c in result["candidates"] if tx.stock.check(c["sku"]) > 0]
            verified = bool(state["draft"] and result["catalog_version"] and available)
            if verified:
                tx.showcase.tested(revision, result["catalog_version"], req.style_id, available)
                tx.operations.audit(
                    "showcase_check", str(revision) + "/" + result["catalog_version"]
                )
            return {"result": result, "available": available, "verified": verified}

    def deploy(
        self, actor: Actor, revision: int, settings_revision: int, action: str, enable: bool
    ):
        actor.allow("admin")
        with self.access.transactions(actor) as tx:
            state = current(tx, revision)
            if state["settings_revision"] != settings_revision:
                raise Conflict("revision")
            if action != "publish" and not state["live"]:
                raise Conflict("unpublished")
            if action == "pause":
                tx.showcase.visibility(revision, False)
            else:
                if tx.analysis.frozen():
                    raise Conflict("experiment")
                origin = self.access.shops[actor.shop].office_origin
                if not origin or not set(tx.showcase.origins()) - {origin}:
                    raise Conflict("domain_required")
                if not state["enabled"]:
                    if not enable:
                        raise Conflict("disabled")
                    tx.showcase.enable()
                    tx.operations.audit("showcase_enable", str(settings_revision + 1))
                if action == "publish":
                    if not state["draft"] or not can_select(tx, state):
                        raise Conflict("preview_required")
                    tx.showcase.publish(revision, state["draft"])
                elif action == "rollback" and state["previous"]:
                    tx.showcase.publish(revision, state["previous"])
                elif action == "resume":
                    tx.showcase.visibility(revision, True)
                else:
                    raise Conflict("no_previous")
            tx.operations.audit("showcase_" + action, str(revision + 1))
            return self.summary(tx, actor)
