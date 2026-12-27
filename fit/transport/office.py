from datetime import datetime
from typing import Annotated, Literal
from urllib.parse import urlsplit

import qrcode
from fastapi import Depends, FastAPI, Request, Response
from pydantic import AwareDatetime, BaseModel, Field

from fit.service.access import Access
from fit.service.office import Office
from fit.service.ports import Actor, Forbidden
from fit.transport.schema import Identifier, Input

type StaffRole = Literal["admin", "technologist", "support", "manager", "analyst"]
type Code = Annotated[str, Field(pattern=r"^[0-9]{6}$")]


class Invitation(Input):
    owner: Identifier
    role: StaffRole
    previous: AwareDatetime | None = None


class Invited(BaseModel):
    link: str
    expires_at: datetime


class Ticket(Input):
    ticket: str = Field(pattern=r"^[a-zA-Z0-9_-]{43}$")


class Enrollment(BaseModel):
    owner: str
    challenge: str
    factor: str
    matrix: list[list[bool]]


class Activation(Input):
    challenge: str = Field(min_length=1, max_length=1024)
    password: str = Field(min_length=12, max_length=256)
    code: Code


class Login(Input):
    owner: Identifier
    password: str = Field(min_length=1, max_length=256)
    code: Code


class Identity(BaseModel):
    shop: str
    owner: str
    role: StaffRole
    session_id: str
    expires_in: int


class Account(BaseModel):
    owner_id: str
    role: StaffRole
    state: Literal["active", "external", "invited", "expired"]
    changed_at: datetime | None
    expires_at: datetime | None


class Accounts(BaseModel):
    origin: str
    members: list[Account]


def office_host(access: Access, req: Request):
    hosts = req.headers.getlist("host")
    if len(hosts) == 1:
        for shop, config in access.shops.items():
            origin = config.office_origin
            if origin and urlsplit(origin).netloc == hosts[0].lower():
                return shop, origin
    raise Forbidden("office")


def same_site(access: Access, req: Request):
    shop, origin = office_host(access, req)
    if (
        req.headers.getlist("x-fit-office") != ["1"]
        or req.headers.get("sec-fetch-site", "same-origin") != "same-origin"
        or (
            (req.method != "GET" or "origin" in req.headers)
            and req.headers.getlist("origin") != [origin]
        )
    ):
        raise Forbidden("office_origin")
    return shop, origin


def cookie(origin: str):
    return "__Host-denim" if origin.startswith("https://") else "denim-local"


def operator(access: Access, req: Request):
    shop, origin = same_site(access, req)
    token = req.cookies.get(cookie(origin), "")
    if not token.startswith(shop + ".") or "authorization" in req.headers:
        raise Forbidden("session")
    actor = access.authenticate(token, origin)
    actor.allow("admin", "manager", "technologist", "analyst", "support")
    return actor


def session_cookie(res: Response, origin: str, data: dict):
    res.set_cookie(
        cookie(origin),
        data["access_token"],
        httponly=True,
        secure=origin.startswith("https://"),
        samesite="strict",
        path="/",
        max_age=data["expires_in"],
    )
    return res


def register_office(app: FastAPI, access: Access, visitor):
    office = Office(access)
    logged = Annotated[Actor, Depends(visitor)]

    @app.get("/v1/admin/accounts", response_model=Accounts)
    def accounts(actor: logged):
        return office.accounts(actor)

    @app.post("/v1/admin/invites", response_model=Invited)
    def invite(payload: Invitation, actor: logged):
        return office.invite(actor, payload.owner, payload.role, payload.previous)

    @app.post("/office/enroll", response_model=Enrollment)
    def enroll(payload: Ticket, req: Request):
        shop, _ = same_site(access, req)
        result = office.enroll(shop, payload.ticket)
        qr = qrcode.QRCode(border=4)
        qr.add_data(result.pop("uri"))
        result["matrix"] = qr.get_matrix()
        return result

    @app.post("/office/activate", status_code=204)
    def activate(payload: Activation, req: Request):
        shop, origin = same_site(access, req)
        data = office.activate(shop, payload.challenge, payload.password, payload.code)
        return session_cookie(Response(status_code=204), origin, data)

    @app.post("/office/login", status_code=204)
    def login(payload: Login, req: Request):
        shop, origin = same_site(access, req)
        data = office.login(shop, payload.owner, payload.password, payload.code)
        return session_cookie(Response(status_code=204), origin, data)

    @app.get("/office/me", response_model=Identity)
    def identity(req: Request):
        return office.identity(operator(access, req))

    @app.post("/office/logout", status_code=204)
    def logout(req: Request):
        _, origin = same_site(access, req)
        try:
            actor = operator(access, req)
        except Forbidden:
            actor = None
        if actor:
            access.close(actor)
        res = Response(status_code=204)
        res.delete_cookie(
            cookie(origin),
            path="/",
            httponly=True,
            secure=origin.startswith("https://"),
            samesite="strict",
        )
        return res
