from dataclasses import asdict
from typing import Protocol
from uuid import uuid4

from fit.domain.fit import Request
from fit.service.access import Access
from fit.service.cases import compare_only, decision_id, fingerprint
from fit.service.ports import Actor, Forbidden, Missing, Unit


class EmbedRepository(Protocol):
    def allowed(self, origin: str) -> bool: ...
    def live(self) -> dict: ...
    def bind(self, session: str, style: str, settings: dict) -> None: ...
    def scope(self) -> str: ...


def require_guest_mode(tx: Unit):
    if tx.analysis.frozen():
        raise Forbidden("experiment")


def require_card(tx: Unit, style: str):
    if not any(item.garment.comparable() for item in tx.catalog.snapshot(style).items):
        raise Missing("grid")


class Embed:
    def __init__(self, access: Access):
        self.access = access

    def check_origin(self, shop: str, origin: str):
        with self.access.transactions(Actor(shop, "", "", "public")) as tx:
            if not tx.embed.allowed(origin):
                raise Forbidden("storefront")

    def start(self, shop: str, origin: str, style: str):
        public = Actor(shop, "", "", "public")
        with self.access.transactions(public) as tx:
            settings = tx.embed.live()
            require_guest_mode(tx)
            require_card(tx, style)
            data = self.access.create(tx.sessions, public, "guest/" + uuid4().hex, origin, "guest")
            tx.embed.bind(data["session_id"], style, settings)
            return {"session": data, "theme": settings["live"]}

    def compare(self, actor: Actor, key: str, req: Request):
        actor.allow("guest")
        with self.access.transactions(actor) as tx:
            if tx.embed.scope() != req.style_id:
                raise Forbidden("product")
            require_guest_mode(tx)
            replay = tx.decisions.claim(key, fingerprint(asdict(req)))
            if replay is not None:
                return replay
            tx.monitoring.count_visit()
            result = compare_only(tx, req, decision_id())
            tx.decisions.complete(key, result)
            return result

    def available(self, actor: Actor, sku: str):
        actor.allow("guest")
        with self.access.transactions(actor) as tx:
            style = tx.embed.scope()
            require_guest_mode(tx)
            snap = tx.catalog.snapshot(style)
            return (
                any(v.sku == sku and v.garment.comparable() for v in snap.items)
                and tx.stock.check(sku) > 0
            )
