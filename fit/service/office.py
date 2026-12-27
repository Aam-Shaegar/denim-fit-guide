import json
import secrets
from contextlib import contextmanager
from datetime import datetime
from functools import lru_cache
from threading import BoundedSemaphore
from time import time
from typing import Protocol
from urllib.parse import urlsplit

import pyotp
from cryptography.exceptions import InvalidKey
from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id

from fit.domain.fit import SizeError
from fit.service.access import Access, Credentials, RateLimit, hash_token
from fit.service.ports import Actor, Conflict, Forbidden, Unit


class OfficeRepository(Protocol):
    def accounts(self) -> list[dict]: ...
    def invite(self, owner: str, role: str, digest: str, previous: datetime | None) -> datetime: ...
    def invited(self, digest: str) -> str: ...
    def activate(self, owner: str, digest: str, password_hash: str, factor: bytes) -> None: ...
    def account(self, owner: str) -> dict | None: ...
    def confirm(self, owner: str, password_hash: str) -> None: ...
    def remaining(self, session: str) -> int: ...


slots = BoundedSemaphore(4)


@contextmanager
def hashing():
    if not slots.acquire(blocking=False):
        raise RateLimit("office_busy")
    try:
        yield
    finally:
        slots.release()


def password_hash(password: str) -> str:
    with hashing():
        return Argon2id(
            salt=secrets.token_bytes(16), length=32, iterations=3, lanes=1, memory_cost=32768
        ).derive_phc_encoded(password.encode())


@lru_cache(maxsize=1)
def unused_hash():
    return password_hash(secrets.token_urlsafe(32))


def office_config(shops: dict[str, Credentials], shop: str) -> tuple[str, Fernet]:
    cfg = shops.get(shop)
    if not cfg or not cfg.office_origin or not cfg.office_key:
        raise Forbidden("office")
    return cfg.office_origin, Fernet(cfg.office_key)


def check_code(factor: str, code: str) -> int:
    now = int(time())
    if not pyotp.TOTP(factor).verify(code, for_time=now):
        raise Forbidden("credentials")
    return now // 30


def issue(tx: Unit, origin: str, owner: str, role: str, previous: datetime | None):
    ticket = secrets.token_urlsafe(32)
    expires = tx.office.invite(owner, role, hash_token(ticket), previous)
    tx.operations.audit("office_reset" if previous else "office_invite", owner + "=" + role)
    return {"link": origin + "/office/#activate=" + ticket, "expires_at": expires}


class Office:
    def __init__(self, access: Access):
        self.access = access

    def accounts(self, actor: Actor):
        actor.allow("admin")
        origin, _ = office_config(self.access.shops, actor.shop)
        with self.access.transactions(actor) as tx:
            return {"origin": origin, "members": tx.office.accounts()}

    def invite(self, actor: Actor, owner: str, role: str, previous: datetime | None):
        actor.allow("admin")
        origin, _ = office_config(self.access.shops, actor.shop)
        if actor.owner == owner:
            raise Forbidden("self_change")
        if owner in (self.access.shops[actor.shop].factors or {}):
            raise Conflict("external_account")
        with self.access.transactions(actor) as tx:
            return issue(tx, origin, owner, role, previous)

    def enroll(self, shop: str, ticket: str):
        origin, vault = office_config(self.access.shops, shop)
        digest = hash_token(ticket)
        with self.access.transactions(Actor(shop, "", "", "auth")) as tx:
            owner = tx.office.invited(digest)
        secret = pyotp.random_base32()
        proof = vault.encrypt(json.dumps(["enroll", shop, owner, digest, secret]).encode())
        return {
            "owner": owner,
            "challenge": proof.decode(),
            "factor": secret,
            "uri": pyotp.TOTP(secret).provisioning_uri(
                name=owner, issuer_name=f"{shop} / {urlsplit(origin).hostname}"
            ),
        }

    def attempt(self, actor: Actor, owner: str) -> bool:
        with self.access.transactions(actor) as tx:
            return tx.sessions.attempt(owner)

    def activate(self, shop: str, challenge: str, password: str, code: str):
        origin, vault = office_config(self.access.shops, shop)
        try:
            kind, tenant, owner, digest, secret = json.loads(vault.decrypt(challenge, ttl=600))
        except (InvalidToken, ValueError) as e:
            raise Forbidden("invitation") from e
        if kind != "enroll" or tenant != shop:
            raise Forbidden("invitation")
        if (
            not password.isprintable()
            or len(password.strip()) < 12
            or password.casefold() == owner.casefold()
        ):
            raise SizeError("password_length")
        actor = Actor(shop, "", owner, "auth")
        with self.access.transactions(actor) as tx:
            if tx.office.invited(digest) != owner:
                raise Forbidden("invitation")
        if not self.attempt(actor, owner):
            raise Forbidden("credentials")
        step = check_code(secret, code)
        secret_hash = password_hash(password)
        encrypted = vault.encrypt(json.dumps(["login", shop, owner, secret]).encode())
        with self.access.transactions(actor) as tx:
            role = tx.sessions.staff(owner, step)
            tx.office.activate(owner, digest, secret_hash, encrypted)
            tx.operations.audit("office_activated", owner)
            return self.access.create(tx.sessions, actor, owner, origin, role)

    def login(self, shop: str, owner: str, password: str, code: str):
        origin, vault = office_config(self.access.shops, shop)
        actor = Actor(shop, "", owner, "auth")
        with self.access.transactions(actor) as tx:
            account = tx.office.account(owner) if tx.sessions.attempt(owner) else None
        check = account["password_hash"] if account else unused_hash()
        try:
            with hashing():
                Argon2id.verify_phc_encoded(password.encode(), check)
            if not account:
                raise Forbidden("credentials")
            kind, tenant, person, secret = json.loads(vault.decrypt(account["factor"]))
        except (InvalidKey, InvalidToken, ValueError) as e:
            raise Forbidden("credentials") from e
        if (kind, tenant, person) != ("login", shop, owner):
            raise Forbidden("credentials")
        step = check_code(secret, code)
        with self.access.transactions(actor) as tx:
            role = tx.sessions.staff(owner, step)
            tx.office.confirm(owner, check)
            tx.operations.audit("office_login", owner)
            return self.access.create(tx.sessions, actor, owner, origin, role)

    def identity(self, actor: Actor):
        actor.allow("admin", "analyst", "manager", "technologist", "support")
        with self.access.transactions(actor) as tx:
            return {
                "shop": actor.shop,
                "owner": actor.owner,
                "session_id": actor.session,
                "role": actor.role,
                "expires_in": tx.office.remaining(actor.session),
            }
