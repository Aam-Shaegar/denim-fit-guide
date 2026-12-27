import json
from dataclasses import replace
from secrets import token_hex, token_urlsafe
from time import time
from unittest.mock import patch

import pyotp
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from fit.factory import merchants
from fit.service.access import Credentials
from fit.service.office import Office
from fit.service.ports import Actor, Conflict, Forbidden
from ops.office import write_invite
from tests.conftest import ORIGIN
from tests.test_people import token

HOST = "https://office.example"
HEADERS = {"Origin": HOST, "X-Fit-Office": "1"}
ACCOUNTS = "/v1/admin/accounts"
INVITES = "/v1/admin/invites"
ENROLL = "/office/enroll"
ACTIVATE = "/office/activate"
LOGIN = "/office/login"
WHO = "/office/me"


@pytest.fixture
def office(api):
    for shop, site in [("sample", HOST), ("alt", "https://other.example")]:
        api.access.shops[shop] = replace(
            api.access.shops[shop], office_origin=site, office_key=Fernet.generate_key().decode()
        )
        with api.db.pool.connection() as conn:
            conn.execute("INSERT INTO storefront VALUES (%s,%s)", (shop, site))
    return TestClient(api.app, base_url=HOST, headers=HEADERS)


def enroll(api, office, role="admin", owner="lead"):
    admin = token(api, "admin")
    result = api.client.post(INVITES, headers=admin, json={"role": role, "owner": owner})
    assert result.is_success
    assert result.json()["link"].startswith(HOST + "/office/#activate=")
    ticket = {"ticket": result.json()["link"].split("=")[1]}
    reply = office.post(ENROLL, json=ticket)
    assert reply.is_success
    secret = reply.json()
    assert secret["owner"] == owner
    assert len(secret["matrix"]) >= 29 and any(any(row) for row in secret["matrix"])
    return ticket, secret


def activate(office, enrollment, now):
    password = token_urlsafe(24)
    code = pyotp.TOTP(enrollment["factor"]).at(now)
    payload = {"challenge": enrollment["challenge"], "password": password, "code": code}
    with patch("fit.service.office.time", return_value=now):
        result = office.post(ACTIVATE, json=payload)
    assert result.status_code == 204 and not result.content
    assert result.headers["cache-control"] == "no-store"
    cookie = result.headers["set-cookie"]
    assert all(
        v in cookie
        for v in ("__Host-denim=", "Secure", "HttpOnly", "SameSite=strict", "Max-Age=900")
    )
    return {"owner": enrollment["owner"], "password": password, "code": code}


def test_session_and_factor(api, office):
    ticket, enrollment = enroll(api, office)
    assert (
        office.post(
            ACTIVATE,
            json={"challenge": enrollment["challenge"], "password": " " * 16, "code": "000000"},
        ).status_code
        == 422
    )
    now = int(time())
    login = activate(office, enrollment, now)
    assert office.post(ENROLL, json=ticket).status_code == 403
    me = office.get(WHO).json()
    assert me["owner"] == "lead" and me["role"] == "admin" and 0 < me["expires_in"] <= 900
    assert "access_token" not in me
    people = office.get(ACCOUNTS).json()
    assert people["members"][0]["state"] == "active"
    assert office.get("/v1/admin").is_success
    assert (
        office.put("/v1/admin/domains", json={"origin": HOST, "active": False}).status_code == 409
    )
    cookie = office.cookies["__Host-denim"]
    with api.db.pool.connection() as db:
        data = db.execute("SELECT * FROM office_account").fetchone()
        assert data["password_hash"].startswith("$argon2id$") and not data["invitation_hash"]
        private = str(data) + str(db.execute("SELECT * FROM audit").fetchall()) + str(people)
        assert not any(
            v in private
            for v in (login["password"], enrollment["factor"], ticket["ticket"], cookie)
        )
    assert office.post("/office/logout").status_code == 204
    assert "__Host-denim" not in office.cookies and office.get(WHO).status_code == 403
    with pytest.raises(Forbidden):
        api.access.authenticate(cookie, HOST)
    with patch("fit.service.office.time", return_value=now):
        assert office.post(LOGIN, json=login).status_code == 403
    login["code"] = pyotp.TOTP(enrollment["factor"]).at(now + 30)
    with patch("fit.service.office.time", return_value=now + 30):
        assert office.post(LOGIN, json=login | {"password": token_hex(14)}).status_code == 403
        assert office.post(LOGIN, json=login).status_code == 204
    with api.db.pool.connection() as db:
        db.execute(
            "UPDATE access_session SET expires_at=now()-interval '1 second' WHERE owner_id='lead'"
        )
    assert office.get(WHO).status_code == 403


def test_reissue_revokes_and_grants(api, office):
    admin = token(api, "admin")
    ticket, enrollment = enroll(api, office, "support")
    assert api.client.get(ACCOUNTS, headers=token(api, "admin", shop="alt")).json()["members"] == []
    member = api.client.get(ACCOUNTS, headers=admin).json()["members"][0]
    change = {"owner": "lead", "role": "support", "previous": member["changed_at"]}
    now = int(time())
    login = activate(office, enrollment, now)
    assert office.get(ACCOUNTS).status_code == 403
    assert office.post(INVITES, json=change).status_code == 403
    assert api.client.post(INVITES, headers=admin, json=change).status_code == 409
    change["previous"] = api.client.get(ACCOUNTS, headers=admin).json()["members"][0]["changed_at"]
    assert (
        api.client.post(INVITES, headers=admin, json=change | {"role": "admin"}).status_code == 409
    )
    renewed = api.client.post(INVITES, headers=admin, json=change)
    assert renewed.is_success
    assert office.get(WHO).status_code == office.post(LOGIN, json=login).status_code == 403
    assert office.post(ENROLL, json=ticket).status_code == 403
    new_ticket = {"ticket": renewed.json()["link"].split("=")[1]}
    new_factor = office.post(ENROLL, json=new_ticket).json()
    activate(office, new_factor, now)
    assert office.get(WHO).json()["role"] == "support"
    for role in ["analyst", None]:
        assert api.client.put(
            "/v1/admin/staff", headers=admin, json={"owner": "lead", "role": role}
        ).is_success
        assert office.get(WHO).status_code == 403
    assert not api.client.get(ACCOUNTS, headers=admin).json()["members"]


def test_office_origin_invitation_and_throttle(api, office):
    ticket, enrollment = enroll(api, office)
    for invalid in [
        {"Origin": ORIGIN},
        {"Host": "other.example"},
        {"X-Fit-Office": "0"},
        {"Sec-Fetch-Site": "cross-site"},
    ]:
        assert office.post(ENROLL, json=ticket, headers=invalid).status_code == 403
    assert api.client.post(HOST + ENROLL, json=ticket).status_code == 403
    api.access.shops["sample"] = replace(
        api.access.shops["sample"], factors={"reserved": pyotp.random_base32()}
    )
    for actor, owner, expected in [
        ("admin", "lead", 409),
        ("admin", "nobody", 403),
        ("admin", "reserved", 409),
        ("analyst", "new", 403),
    ]:
        assert (
            api.client.post(
                INVITES, headers=token(api, actor), json={"role": "admin", "owner": owner}
            ).status_code
            == expected
        )
    now = int(time())
    code = pyotp.TOTP(enrollment["factor"]).at(now)
    valid = {"challenge": enrollment["challenge"], "password": token_urlsafe(24), "code": code}
    wrong = str((int(code) + 1) % 1_000_000).zfill(6)
    with patch("fit.service.office.time", return_value=now):
        for _ in range(5):
            assert office.post(ACTIVATE, json=valid | {"code": wrong}).status_code == 403
        assert office.post(ACTIVATE, json=valid).status_code == 403
    with api.db.pool.connection() as conn:
        conn.execute("UPDATE office_account SET expires_at=now()")
    assert office.post(ENROLL, json=ticket).status_code == 403
    assert office.post(ACTIVATE, json=valid).json()["code"] == "invitation"
    assert office.post(ACTIVATE, json=valid | {"challenge": "invalid"}).status_code == 403
    assert (
        office.post(
            LOGIN, json={"owner": "unknown", "password": token_hex(12), "code": code}
        ).status_code
        == 403
    )


def test_pending_role_and_tenant_boundary(api, office):
    ticket, enrollment = enroll(api, office, "support")
    admin = token(api, "admin")
    assert api.client.put(
        "/v1/admin/staff", headers=admin, json={"owner": "lead", "role": "admin"}
    ).is_success
    assert office.post(ENROLL, json=ticket).status_code == 403
    service = Office(api.access)
    with pytest.raises(Forbidden):
        service.activate("alt", enrollment["challenge"], token_hex(18), "123456")
    with pytest.raises(Forbidden):
        service.accounts(Actor("unknown", "", "a", "admin"))


def test_provisioning_is_atomic(database, tmp_path):
    cfg = {
        "seed": Credentials(
            token_hex(32),
            token_hex(32),
            office_origin=HOST,
            office_key=Fernet.generate_key().decode(),
        )
    }
    path = tmp_path / "admin"
    temp = tmp_path / "next"

    def run(action, target=path):
        write_invite(database.pool.conninfo, cfg, action, "seed", "chief", target)

    run("init")
    old = path.read_text().strip()
    assert old.startswith(HOST + "/office/#activate=") and path.stat().st_mode & 0o077 == 0
    with pytest.raises(FileExistsError):
        run("reset")
    with pytest.raises(ValueError):
        run("init", temp)
    with pytest.raises(Conflict):
        run("connect", temp)
    with database.pool.connection() as conn:
        row = conn.execute(
            "SELECT enabled,integration_enabled FROM shop WHERE shop='seed'"
        ).fetchone()
        assert row and not any(row.values())
    run("reset", temp)
    assert temp.read_text().strip() != old


def test_credential_configuration(tmp_path, monkeypatch):
    cfg = tmp_path / "shops"
    monkeypatch.setenv("TF_SHOPS_FILE", str(cfg))
    monkeypatch.setenv("TF_ENV", "production")

    def fresh(origin):
        return {
            "integration_key": token_hex(32),
            "event_key": token_hex(32),
            "office_origin": origin,
            "office_key": Fernet.generate_key().decode(),
        }

    first, second = fresh(HOST), fresh("https://alt.example")
    cfg.write_text(json.dumps({"a": first, "b": second}))
    assert set(merchants()) == {"a", "b"}
    for invalid in [
        first | {"office_origin": None},
        second | {"office_key": first["office_key"]},
        *(
            fresh(site)
            for site in [
                HOST,
                "http://127.0.0.1:8000",
                HOST + "/foo",
                HOST + ":443",
                HOST + ":00023",
                HOST + "#x",
            ]
        ),
    ]:
        cfg.write_text(json.dumps({"a": first, "b": invalid}))
        with pytest.raises(ValueError):
            merchants()
