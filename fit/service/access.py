import base64
import hashlib
import hmac
import re
import secrets
from dataclasses import dataclass
from time import time
from typing import Protocol
from uuid import uuid4

import pyotp
from cryptography.fernet import Fernet

from fit.service.ports import Actor, Forbidden, Transactions


class RateLimit(Exception):
    pass


@dataclass(frozen=True)
class Credentials:
    integration_key: str
    event_key: str
    factors: dict[str, str] | None = None
    model_url: str | None = None
    model_key: str | None = None
    office_origin: str | None = None
    office_key: str | None = None

    def __post_init__(self):
        if (
            len(self.integration_key) < 32
            or len(self.event_key) < 32
            or self.event_key == self.integration_key
            or bool(self.model_key) != bool(self.model_url)
            or (
                self.model_key
                and (
                    len(self.model_key) < 32
                    or self.model_key in (self.integration_key, self.event_key)
                )
            )
        ):
            raise ValueError("distinct server credentials required")
        if (self.office_origin is None) != (self.office_key is None):
            raise ValueError("office configuration")
        if self.office_key is not None:
            Fernet(self.office_key)
            if self.office_key in (self.integration_key, self.event_key, self.model_key):
                raise ValueError("distinct office key required")
        for owner, secret in (self.factors or {}).items():
            if not re.fullmatch(r"[a-zA-Z0-9_.-]{1,80}", owner) or not re.fullmatch(
                r"[A-Z2-7]{32,128}", secret
            ):
                raise ValueError("second factor configuration")
            base64.b32decode(secret + "=" * (-len(secret) % 8))


class Sessions(Protocol):
    def create(self, session: Actor, origin: str, digest: str) -> None: ...
    def find(self, digest: str, origin: str | None, limit: int) -> Actor: ...
    def revoke(self, session: str) -> None: ...
    def sweep(self) -> None: ...
    def attempt(self, owner: str) -> bool: ...
    def staff(self, owner: str, step: int) -> str: ...
    def integration(self) -> bool: ...


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def require_integration(sessions: Sessions):
    if not sessions.integration():
        raise Forbidden("integration_disabled")


class Access:
    def __init__(self, transactions: Transactions, shops: dict[str, Credentials], limit: int = 120):
        self.transactions = transactions
        self.shops = shops
        self.limit = limit

    def merchant(self, shop: str, key: str) -> Actor:
        creds = self.shops.get(shop)
        if not creds or not hmac.compare_digest(creds.integration_key.encode(), key.encode()):
            raise Forbidden("merchant")
        return Actor(shop, "server", "merchant", "integration")

    def staff(self, merchant: Actor, owner: str, origin: str, code: str) -> dict:
        merchant.allow("integration")
        with self.transactions(merchant) as tx:
            allowed = tx.sessions.attempt(owner)
        if not allowed:
            raise Forbidden("second_factor")
        secret = (self.shops[merchant.shop].factors or {}).get(owner)
        now = int(time())
        if not secret or not pyotp.TOTP(secret).verify(code, for_time=now):
            raise Forbidden("second_factor")
        with self.transactions(merchant) as tx:
            role = tx.sessions.staff(owner, now // 30)
            return self.create(tx.sessions, merchant, owner, origin, role)

    def integration(self, actor: Actor):
        actor.allow("integration")
        with self.transactions(actor) as tx:
            require_integration(tx.sessions)

    def issue(self, merchant: Actor, owner: str, origin: str, role: str = "shopper") -> dict:
        merchant.allow("integration")
        with self.transactions(merchant) as tx:
            return self.create(tx.sessions, merchant, owner, origin, role)

    def create(self, sessions: Sessions, merchant: Actor, owner: str, origin: str, role: str):
        session = Actor(merchant.shop, "s_" + uuid4().hex, owner, role)
        token = merchant.shop + "." + secrets.token_urlsafe(32)
        sessions.create(session, origin, hash_token(token))
        return {
            "session_id": session.session,
            "access_token": token,
            "expires_in": 900,
            "role": role,
        }

    def authenticate(self, token: str, origin: str | None) -> Actor:
        shop, sep, part = token.partition(".")
        if not sep or shop not in self.shops or not re.fullmatch(r"[a-zA-Z0-9_-]{43}", part):
            raise Forbidden("token")
        with self.transactions(Actor(shop, "", "", "auth")) as tx:
            return tx.sessions.find(hash_token(token), origin, self.limit)

    def close(self, actor: Actor):
        with self.transactions(actor, revoking=True) as tx:
            tx.sessions.revoke(actor.session)
