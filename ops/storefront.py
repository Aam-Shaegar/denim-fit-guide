import hashlib
import hmac
import os
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from secrets import token_hex

import httpx
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from fit.factory import config
from fit.service.access import Access
from fit.service.cases import ImportCatalog
from fit.service.catalog import CatalogWorker
from fit.service.ports import Actor
from ops.example import sample


def app():
    if os.getenv("TF_ENV") != "development":
        raise RuntimeError("local only")
    db, shops, store = config()
    origin = os.environ["TF_ORIGIN"]
    key = shops["sample"].integration_key
    api = os.environ["TF_API"]
    headers = {"X-Shop": "sample", "X-Store-Key": key}
    merchant = Actor("sample", "server", "shop", "integration")

    @asynccontextmanager
    async def life(app):
        with db.pool:
            async with httpx.AsyncClient(base_url=api, timeout=4, trust_env=False) as client:
                app.state.client = client
                yield

    site = FastAPI(lifespan=life, openapi_url=None)
    site.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1"])

    @site.middleware("http")
    async def local(req, call_next):
        if req.method not in {"GET", "HEAD"} and req.headers.get("origin") != origin:
            return Response(status_code=403)
        try:
            res = await call_next(req)
        except httpx.HTTPError:
            return JSONResponse({"code": "offline"}, 503)
        res.headers["Cache-Control"] = "no-store"
        res.headers["X-Content-Type-Options"] = "nosniff"
        res.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'"
        )
        return res

    @site.api_route("/v1/{path:path}", methods=["GET", "POST", "DELETE", "PUT", "PATCH"])
    async def proxy(req: Request, path: str):
        target = "/v1/" + path
        if req.url.query:
            target += "?" + req.url.query
        allowed = {
            n: v
            for n, v in req.headers.items()
            if n in ("authorization", "content-type", "idempotency-key", "origin")
        }
        res = await site.state.client.request(
            req.method, target, headers=allowed, content=await req.body()
        )
        return Response(
            res.content,
            res.status_code,
            headers={
                n: v for n, v in res.headers.items() if n in ("content-type", "server-timing")
            },
        )

    def sign(owner):
        return hmac.digest(key.encode(), owner.encode(), "sha256").hex()

    @site.post("/lab/session")
    async def session(req: Request):
        cookie = req.cookies.get("buyer", "")
        owner, _, sig = cookie.partition(".")
        if not owner or not hmac.compare_digest(sig.encode(), sign(owner).encode()):
            owner = token_hex(16)
        res = await site.state.client.post(
            "/v1/sessions", headers=headers, json={"owner": owner, "origin": origin}
        )
        response = JSONResponse(res.json(), res.status_code)
        response.set_cookie(
            "buyer", owner + "." + sign(owner), httponly=True, samesite="strict", max_age=86400
        )
        return response

    @site.post("/lab/staff/{role}")
    def local_role(role: str):
        if role not in {"technologist", "admin", "support", "manager", "analyst"}:
            raise HTTPException(404)
        return Access(db.transaction, shops).issue(merchant, "lab_" + role, origin, role)

    @site.get("/lab/state")
    def state():
        with db.pool.connection() as conn:
            row = conn.execute("""SELECT mm FROM measurement m JOIN shop s ON s.shop=m.shop AND s.active_version=m.version
                WHERE m.shop='sample' AND sku='B410-29-32' AND zone='waist'""").fetchone()
        with db.transaction(merchant) as tx:
            return {
                "tie": bool(row and row["mm"] == 393),
                "available": tx.stock.check("B410-30-32") > 0,
            }

    @site.post("/lab/buy/{sku}")
    def buy(sku: str):
        with db.transaction(merchant) as tx:
            return {"available": sku in {"B410-29-32", "B410-30-32"} and tx.stock.check(sku) > 0}

    @site.post("/lab/scene/{name}")
    def action(name: str):
        if name not in {"empty", "tie", "reset"}:
            raise HTTPException(404)
        if name != "empty":
            data = sample()
            if name == "tie":
                data = data.replace(b"37.5", b"39.3")
            ImportCatalog(db.transaction, store).execute(merchant, data)
            worker = CatalogWorker(db.transaction, store)
            worker.run(Actor("sample", "worker", "jobs", "worker"))
            with db.pool.connection() as conn:
                version = conn.execute(
                    "SELECT version FROM catalog WHERE shop='sample' AND digest=%s",
                    (hashlib.sha256(data).hexdigest(),),
                ).fetchone()
                if not version:
                    raise HTTPException(503)
                conn.execute(
                    "UPDATE shop SET active_version=%s,enabled=true WHERE shop='sample'",
                    (version["version"],),
                )
        with db.transaction(merchant) as tx:
            tx.stock.update("B410-30-32", 0 if name == "empty" else 4, datetime.now(UTC))
        return {"ok": True}

    site.mount("/", StaticFiles(directory="dist", html=True))
    return site
