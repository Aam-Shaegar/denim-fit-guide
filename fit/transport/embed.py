import re
from typing import Annotated

from fastapi import Depends, FastAPI, Header, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

from fit.service.access import Access
from fit.service.embed import Embed
from fit.service.ports import Actor, Forbidden
from fit.transport.office import office_host
from fit.transport.schema import Identifier, Input, Recommendation, Result, Session
from fit.transport.showcase import Theme
from fit.transport.views import Availability


class OpenCard(Input):
    style_id: Identifier


class CardSession(BaseModel):
    theme: Theme
    session: Session


def register_embed(app: FastAPI, access: Access):
    service = Embed(access)
    bearer = HTTPBearer()

    def site(req: Request):
        shop, office = office_host(access, req)
        origins = req.headers.getlist("origin")
        if (
            len(origins) != 1
            or origins[0] == office
            or "cookie" in req.headers
            or "x-fit-office" in req.headers
        ):
            raise Forbidden("storefront")
        origin = origins[0]
        service.check_origin(shop, origin)
        req.state.shop = shop
        req.state.embed_origin = origin
        return shop, origin

    def guest(req: Request, auth: Annotated[HTTPAuthorizationCredentials, Depends(bearer)]):
        shop, origin = site(req)
        if not auth.credentials.startswith(shop + "."):
            raise Forbidden("session")
        actor = access.authenticate(auth.credentials, origin)
        actor.allow("guest")
        return actor

    logged = Annotated[Actor, Depends(guest)]

    @app.options("/embed/{route:path}", include_in_schema=False)
    def preflight(req: Request, route: str):
        methods = {"start": "POST", "compare": "POST", "session": "DELETE"}
        method = "GET" if re.fullmatch(r"stock/[a-zA-Z0-9_.-]{1,80}", route) else methods.get(route)
        if not method or req.headers.get("access-control-request-method") != method:
            raise Forbidden("method")
        site(req)
        return Response(
            status_code=204,
            headers={
                "Access-Control-Allow-Methods": method,
                "Access-Control-Allow-Headers": "Authorization, Content-Type, Idempotency-Key",
                "Access-Control-Max-Age": "300",
                "Vary": "Access-Control-Request-Method, Access-Control-Request-Headers",
            },
        )

    @app.post("/embed/start", response_model=CardSession)
    def start(req: Request, payload: OpenCard):
        shop, origin = site(req)
        if "authorization" in req.headers:
            raise Forbidden("credentials")
        return service.start(shop, origin, payload.style_id)

    @app.post("/embed/compare", response_model=Result, response_model_exclude_unset=True)
    def compare(
        payload: Recommendation, actor: logged, idempotency_key: Annotated[Identifier, Header()]
    ):
        if payload.session_id != actor.session:
            raise Forbidden("session_mismatch")
        return service.compare(actor, idempotency_key, payload.request())

    @app.get("/embed/stock/{sku}", response_model=Availability)
    def available(sku: Identifier, actor: logged):
        return {"available": service.available(actor, sku)}

    @app.delete("/embed/session", status_code=204)
    def end(actor: logged):
        access.close(actor)
