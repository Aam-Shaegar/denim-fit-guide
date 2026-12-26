from dataclasses import replace

import pyotp

from fit.service.people import People
from tests.conftest import ORIGIN, PATH, RAW, SYSTEM, WORKER


def token(api, role, owner="nobody", shop="sample"):
    sess = api.access.issue(replace(SYSTEM, shop=shop), owner, ORIGIN, role)
    return {"Authorization": "Bearer " + sess["access_token"], "Origin": ORIGIN}


def test_tf07(api):
    c, h = api.client, api.headers
    profile = "/v1/profile"
    item = {"label": "A W29", "reference": RAW["reference"]}
    assert c.put(profile + "/items", headers=h, json=item).status_code == 403
    assert c.put(profile + "/consent", headers=h, json={"store": True, "training": True}).is_success
    assert c.put(profile + "/items", headers=h, json=item).is_success
    r = c.get(profile, headers=h).json()["items"][0]
    assert r["waist_mm"] == 390
    update = item | {"id": r["id"], "revision": r["revision"], "label": "A исправлено"}
    assert c.put(profile + "/items", headers=h, json=update).is_success
    assert c.put(profile + "/items", headers=h, json=update).status_code == 409
    assert not c.get(profile, headers=token(api, "shopper", "v1", "alt")).json()["items"]
    assert not c.get(profile, headers=token(api, "shopper", "other")).json()["items"]
    support = token(api, "support")
    assert c.get(profile, headers=support).status_code == 403
    decision = c.post(PATH, json=RAW, headers=h).json()["decision_id"]
    diagnostic = "/v1/support/" + decision
    details = c.get(diagnostic, headers=support)
    assert details.is_success and details.json()["catalog_version"] == "c17"
    assert all(
        f not in details.text
        for f in ["waist", "delta", "owner", "reference", "candidates", "session_id"]
    )
    assert c.get(diagnostic, headers=token(api, "support", shop="alt")).status_code == 404
    with api.db.pool.connection() as conn:
        conn.execute(
            """INSERT INTO training_input(shop,owner_id,decision_id,sku,features)
            VALUES('sample','v1',%s,'B410-30-32','[5,0]') ON CONFLICT DO NOTHING""",
            (decision,),
        )
    use = People(api.db.transaction)
    assert use.training(WORKER)
    assert c.delete(profile, headers=h).status_code == 202
    assert c.get(profile, headers=h).status_code == 403
    assert c.get(profile, headers=token(api, "shopper", "v1")).status_code == 403
    assert use.training(WORKER) == []
    with api.db.transaction(WORKER) as tx:
        assert tx.profiles.purge() == 1 and tx.profiles.purge() == 0
    with api.db.pool.connection() as conn:
        assert not conn.execute("SELECT id FROM reference_item").fetchall()
        assert not conn.execute("SELECT sku FROM training_input").fetchall()
        assert not conn.execute("SELECT answer FROM replay").fetchall()


def test_review_and_quarantine(api):
    c = api.client
    tech = token(api, "technologist")
    url = "/v1/quality"
    assert c.get(url, headers=api.headers).status_code == 403
    assert len(c.get(url, headers=tech).json()["measurements"]) == 12
    task = c.post(
        url + "/tasks", headers=token(api, "manager"), json={"batch": "B04", "problem": "returns"}
    ).json()["id"]
    for checked, version, expected in [(False, "c17", 403), (True, "c18", 409), (True, "c17", 200)]:
        res = c.post(
            f"{url}/tasks/{task}/verify",
            headers=tech,
            json={"checked": checked, "version": version},
        )
        assert res.status_code == expected
    for active, expected in [(True, 0), (False, 2)]:
        assert c.put(
            url + "/quarantine", json={"batch": "B04", "active": active}, headers=tech
        ).is_success
        assert len(c.get("/v1/grid/B-410-blue", headers=api.headers).json()["items"]) == expected
        assert c.get("/v1/grid/A-205", headers=api.headers).json()["items"]


def test_second_factor_and_revocation(api):
    c = api.client
    admin = token(api, "admin", "a")
    assert c.put(
        "/v1/admin/staff", json={"owner": "t", "role": "support"}, headers=admin
    ).is_success
    secret = pyotp.random_base32()
    api.access.shops["sample"] = replace(api.access.shops["sample"], factors={"t": secret})
    url = "/v1/staff/sessions"
    payload = {"owner": "t", "origin": ORIGIN, "code": pyotp.TOTP(secret).now()}
    r = c.post(url, headers=api.merchant, json=payload)
    assert r.is_success
    assert c.post(url, headers=api.merchant, json=payload).status_code == 403
    employee = {"Authorization": "Bearer " + r.json()["access_token"]}
    assert c.get("/v1/support/d1", headers=employee).status_code == 404
    c.put("/v1/admin/staff", json={"owner": "t", "role": None}, headers=admin).raise_for_status()
    assert c.get("/v1/support/d1", headers=employee).status_code == 403
    for active in (True, False):
        assert c.put(
            "/v1/admin/domains",
            json={"origin": "https://demo.example", "active": active},
            headers=admin,
        ).is_success
    settings = {"revision": 1, "retention_days": 5, "enabled": False, "integration_enabled": False}
    assert c.put("/v1/admin/settings", headers=admin, json=settings).is_success
    assert c.put("/v1/admin/settings", headers=admin, json=settings).status_code == 409
    assert c.post(PATH, headers=api.headers, json=RAW).json()["status"] == "abstain"
    assert (
        c.post(
            "/v1/imports", headers=api.merchant | {"Content-Type": "text/csv"}, content=b"x"
        ).status_code
        == 403
    )
