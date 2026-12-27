from contextlib import asynccontextmanager
from datetime import date
from time import perf_counter
from typing import Annotated

from fastapi import Body, Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from fit.domain.fit import SizeError
from fit.service.access import Access, RateLimit
from fit.service.cases import ImportCatalog, Recommend, grid_info, select, stock_update
from fit.service.monitoring import Monitoring
from fit.service.ports import Actor, Conflict, Forbidden, Missing, Unavailable
from fit.transport.analytics import register_analytics
from fit.transport.embed import register_embed
from fit.transport.events import register_events
from fit.transport.inventory import register_inventory
from fit.transport.office import office_host, operator, register_office
from fit.transport.people import register_people
from fit.transport.schema import Identifier, Recommendation, Result, Session, SessionRequest, Stock
from fit.transport.showcase import register_showcase
from fit.transport.telemetry import Traffic
from fit.transport.views import Availability, Failure, Grid, Health, Readiness, Upload


def create_app(
    access: Access, recommend: Recommend, imports: ImportCatalog, resources, ready
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app):
        with resources():
            yield

    app = FastAPI(
        title="Denim Fit Guide",
        docs_url=None,
        redoc_url=None,
        version="1.0.0",
        lifespan=lifespan,
        responses={
            code: {"model": Failure} for code in (401, 403, 404, 409, 411, 413, 422, 429, 503)
        },
    )
    bearer = HTTPBearer(auto_error=False)
    traffic = Traffic()
    monitoring = Monitoring(access.transactions)

    def visitor(
        req: Request, auth: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]
    ) -> Actor:
        if "x-fit-office" in req.headers:
            actor = operator(access, req)
        elif auth:
            actor = access.authenticate(auth.credentials, req.headers.get("origin"))
            if actor.role == "guest":
                raise Forbidden("guest_session")
        else:
            raise HTTPException(401)
        req.state.shop = actor.shop
        return actor

    def merchant(
        req: Request, x_shop: Annotated[Identifier, Header()], x_store_key: Annotated[str, Header()]
    ) -> Actor:
        actor = access.merchant(x_shop, x_store_key)
        req.state.shop = actor.shop
        return actor

    @app.middleware("http")
    async def measure(request, call_next):
        start = perf_counter()
        length = request.headers.get("content-length", "0")
        if request.headers.get("transfer-encoding") and request.method in {"POST", "PUT", "PATCH"}:
            return JSONResponse({"code": "length_required"}, 411)
        if (
            not length.isascii()
            or not length.isdecimal()
            or len(length) > 10
            or int(length) > 5_000_000
        ):
            return JSONResponse({"code": "payload_size"}, 413)
        is_office = request.url.path == "/office" or request.url.path.startswith("/office/")
        if is_office:
            try:
                office_host(access, request)
            except Forbidden:
                return JSONResponse({"code": "office"}, 403)
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
        finally:
            elapsed = (perf_counter() - start) * 1000
            traffic.record(getattr(request.state, "shop", None), status, elapsed)
        if is_office:
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; script-src 'self'; style-src 'self'; "
                "img-src 'self' data: blob:; frame-ancestors 'none'; "
                "base-uri 'none'; object-src 'none'; form-action 'self'"
            )
            response.headers["Referrer-Policy"] = "no-referrer"
            response.headers["X-Frame-Options"] = "DENY"
            response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        if origin := getattr(request.state, "embed_origin", None):
            response.headers["Access-Control-Allow-Origin"] = origin
            response.headers.add_vary_header("Origin")
        response.headers["Server-Timing"] = f"app;dur={elapsed:.3f}"
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        return JSONResponse({"code": "invalid_request"}, 422)

    @app.exception_handler(401)
    async def unauthorized(request, exc):
        return JSONResponse({"code": "authentication"}, 401, headers={"WWW-Authenticate": "Bearer"})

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

    @app.get("/v1/admin/health", response_model=Health)
    def health(actor: Annotated[Actor, Depends(visitor)], month: date | None = None):
        if month and month.year >= 9999:
            raise SizeError("month")
        return monitoring.summary(actor, month) | {"process": traffic.read(actor.shop)}

    @app.get("/ready", response_model=Readiness)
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
    )
    def explain(
        payload: Recommendation,
        actor: Annotated[Actor, Depends(visitor)],
        idempotency_key: Annotated[Identifier, Header()],
    ):
        if actor.session != payload.session_id:
            raise Forbidden("session_mismatch")
        return recommend.execute(actor, idempotency_key, payload.request())

    @app.get("/v1/stock/{sku}", response_model=Availability)
    def stock(sku: Identifier, actor: Annotated[Actor, Depends(visitor)]):
        return {"available": select(access.transactions, actor, sku)}

    @app.put("/v1/stock/{sku}", status_code=204)
    def update(sku: Identifier, payload: Stock, actor: Annotated[Actor, Depends(merchant)]):
        stock_update(access.transactions, actor, sku, payload.quantity, payload.observed_at)
        return Response(status_code=204)

    @app.post("/v1/imports", status_code=202, response_model=Upload)
    def upload(
        content: Annotated[bytes, Body(media_type="text/csv", min_length=1, max_length=5_000_000)],
        actor: Annotated[Actor, Depends(merchant)],
    ):
        access.integration(actor)
        return {"job_id": imports.execute(actor, content)}

    @app.get("/v1/grid/{style}", response_model=Grid)
    def grid(style: Identifier, actor: Annotated[Actor, Depends(visitor)]):
        return grid_info(access.transactions, actor, style)

    register_office(app, access, visitor)
    register_showcase(app, access, visitor)
    register_inventory(app, imports, visitor)
    register_embed(app, access)
    register_people(app, access, visitor, merchant, imports)
    register_events(app, access, merchant)
    register_analytics(app, access, visitor)
    return app
