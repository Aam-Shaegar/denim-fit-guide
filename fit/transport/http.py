from contextlib import asynccontextmanager
from time import perf_counter
from typing import Annotated

from fastapi import Body, Depends, FastAPI, Header, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from fit.domain.fit import SizeError
from fit.service.access import Access, RateLimit
from fit.service.cases import ImportCatalog, Recommend, grid_info, select, stock_update
from fit.service.ports import Actor, Conflict, Forbidden, Missing, Unavailable
from fit.transport.analytics import register_analytics
from fit.transport.events import register_events
from fit.transport.people import register_people
from fit.transport.schema import Identifier, Recommendation, Result, Session, SessionRequest, Stock


def create_app(
    access: Access, recommend: Recommend, imports: ImportCatalog, resources, ready
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app):
        with resources():
            yield

    app = FastAPI(title="Denim Fit Guide", version="1.0.0", lifespan=lifespan)
    bearer = HTTPBearer()

    def visitor(
        req: Request, auth: Annotated[HTTPAuthorizationCredentials, Depends(bearer)]
    ) -> Actor:
        return access.authenticate(auth.credentials, req.headers.get("origin"))

    def merchant(
        x_shop: Annotated[Identifier, Header()], x_store_key: Annotated[str, Header()]
    ) -> Actor:
        return access.merchant(x_shop, x_store_key)

    @app.middleware("http")
    async def measure(request, call_next):
        start = perf_counter()
        length = request.headers.get("content-length", "0")
        if not length.isdecimal() or len(length) > 10 or int(length) > 5_000_000:
            return JSONResponse({"code": "payload_size"}, 413)
        response = await call_next(request)
        response.headers["Server-Timing"] = f"app;dur={(perf_counter() - start) * 1000:.3f}"
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        return JSONResponse(
            {"code": "invalid_request", "fields": [list(e["loc"]) for e in exc.errors()]}, 422
        )

    errors = {
        Forbidden: 403,
        Missing: 404,
        Conflict: 409,
        SizeError: 422,
        Unavailable: 503,
        RateLimit: 429,
    }

    async def failure(request, exc):
        return JSONResponse({"code": str(exc)}, errors[type(exc)])

    for error in errors:
        app.add_exception_handler(error, failure)

    @app.get("/ready")
    def readiness():
        ready()
        return {"status": "ready"}

    @app.post("/v1/sessions", response_model=Session)
    def issue(payload: SessionRequest, actor: Annotated[Actor, Depends(merchant)]):
        return access.issue(actor, payload.owner, payload.origin)

    @app.delete("/v1/session", status_code=204)
    def revoke(actor: Annotated[Actor, Depends(visitor)]):
        access.close(actor)
        return Response(status_code=204)

    @app.post(
        "/v1/recommendations",
        response_model=Result,
        response_model_exclude_unset=True,
        responses={
            409: {"description": "Request key reused"},
            403: {"description": "Session denied"},
        },
    )
    def explain(
        payload: Recommendation,
        actor: Annotated[Actor, Depends(visitor)],
        idempotency_key: Annotated[Identifier, Header()],
    ):
        if actor.session != payload.session_id:
            raise Forbidden("session_mismatch")
        return recommend.execute(actor, idempotency_key, payload.request())

    @app.get("/v1/stock/{sku}")
    def stock(sku: Identifier, actor: Annotated[Actor, Depends(visitor)]) -> dict[str, bool]:
        return {"available": select(access.transactions, actor, sku)}

    @app.put("/v1/stock/{sku}", status_code=204)
    def update(sku: Identifier, payload: Stock, actor: Annotated[Actor, Depends(merchant)]):
        access.integration(actor)
        stock_update(access.transactions, actor, sku, payload.quantity, payload.observed_at)
        return Response(status_code=204)

    @app.post("/v1/imports", status_code=202)
    def upload(
        content: Annotated[bytes, Body(media_type="text/csv", min_length=1, max_length=5_000_000)],
        actor: Annotated[Actor, Depends(merchant)],
    ):
        access.integration(actor)
        return {"job_id": imports.execute(actor, content)}

    @app.get("/v1/grid/{style}")
    def grid(style: Identifier, actor: Annotated[Actor, Depends(visitor)]):
        return grid_info(access.transactions, actor, style)

    register_people(app, access, visitor, merchant, imports)
    register_events(app, access, merchant)
    register_analytics(app, access, visitor)
    return app
