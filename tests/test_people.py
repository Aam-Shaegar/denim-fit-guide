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


def test_duplicate_customer_and_staff_names(api):
    employee = token(api, "support", "v1")
    assert api.client.put(
        "/v1/profile/consent", headers=api.headers, json={"store": True}
    ).is_success
    answer = api.client.post(PATH, headers=api.headers, json=RAW).json()
    path = "/v1/support/" + answer["decision_id"]
    assert api.client.get(path, headers=employee).is_success
    assert api.client.delete("/v1/profile", headers=api.headers).status_code == 202
    assert api.client.get(path, headers=employee).is_success
    assert api.client.get("/v1/profile", headers=api.headers).status_code == 403


def test_strict_host_and_code(api):
    admin = token(api, "admin")
    c = api.client
    for host in (
        "a..example",
        "a.-example",
        "a.example-:30",
        "x." + "a" * 64,
        "a.example:0",
        "a.example:70000",
    ):
        payload = {"origin": "https://" + host, "active": True}
        assert c.put("/v1/admin/domains", headers=admin, json=payload).status_code == 422
    for host in ("x.example:65535", "x.example:1", "x.example", "xn--80a.example"):
        payload = {"origin": "https://" + host, "active": True}
        c.put("/v1/admin/domains", headers=admin, json=payload).raise_for_status()
    payload = {"owner": "v1", "origin": ORIGIN, "code": "٠١٢٣٤٥"}
    assert c.post("/v1/staff/sessions", headers=api.merchant, json=payload).status_code == 422


def test_technologist_paging_and_exact_history(api, files):
    from fit.service.cases import ImportCatalog
    from fit.service.catalog import CatalogWorker
    from ops.example import sample

    url = "/v1/quality"
    tech = token(api, "technologist")
    header, row, *_ = sample().decode().splitlines()
    data = [
        header,
        *[
            row.replace("B410-29-32", f"sku-{i:03d}").replace("B04", f"lot-{i:03d}")
            for i in range(140)
        ],
        *sample().decode().splitlines()[1:],
    ]
    ImportCatalog(api.db.transaction, files).execute(SYSTEM, "\n".join(data).encode())
    assert CatalogWorker(api.db.transaction, files).run(WORKER)
    with api.db.pool.connection() as conn:
        conn.execute("""INSERT INTO issue(shop,batch,problem)
          SELECT 'sample','lot-'||lpad(i::text,3,'0'),'returns' FROM generate_series(0,151) i""")
        conn.execute("""INSERT INTO job(shop,kind,dedup,object_key,state,result)
          SELECT 'sample','import','archived-'||i,'','done','obsolete' FROM generate_series(1,10) i""")

    def get(**params):
        return api.client.get(url, headers=tech, params=params).raise_for_status().json()

    first = get()
    assert len(first["issues"]) == 20 and first["more_issues"] and first["more_jobs"]
    assert len(first["measurements"]) == 100 and first["more_items"]
    last = get(issue_page=8, item_page=6, job_page=2)
    assert len(last["issues"]) == 12 and not last["more_issues"]
    assert len(last["jobs"]) == 2 and not last["more_jobs"]
    assert len(last["measurements"]) == 84 and not last["more_items"]
    assert last["issues"][-1]["batch"] == "lot-000"
    current = get(batch="lot-130")
    assert len(current["issues"]) == 1 and len(current["measurements"]) == 4
    old = get(batch="B04", sku="B410-30-32")
    assert [(r["version"], r["active"]) for r in old["measurements"]] == [("c18", True)] * 4 + [
        ("c17", False)
    ] * 4
    assert not get(batch="other")["measurements"]
    assert api.client.get(url + "?issue_page=0", headers=tech).status_code == 422
    assert api.client.get(url + "?item_page=1000001", headers=tech).status_code == 422
    assert api.client.get(url + "?batch=%00", headers=tech).status_code == 422
    assert not api.client.get(
        url + "?batch=B04", headers=token(api, "technologist", shop="alt")
    ).json()["measurements"]


def test_lock_shopper_sessions_before_erasing_items(api, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    import pytest
    from psycopg.errors import LockNotAvailable

    from fit.repository.people import PgProfiles
    from fit.service.ports import Forbidden

    people = People(api.db.transaction)
    people.consent(
        api.access.authenticate(api.headers["Authorization"].split()[1], ORIGIN), True, True, True
    )

    def issue(role):
        session = api.access.issue(SYSTEM, "v1", ORIGIN, role)
        return api.access.authenticate(session["access_token"], ORIGIN)

    first, second, employee = issue("shopper"), issue("shopper"), issue("support")
    entered, finish = Event(), Event()
    forget = PgProfiles.forget

    def stop_before_update(profile):
        entered.set()
        assert finish.wait(5)
        forget(profile)

    monkeypatch.setattr(PgProfiles, "forget", stop_before_update)
    with ThreadPoolExecutor(max_workers=2) as pool:
        running = pool.submit(people.delete, first)
        try:
            assert entered.wait(5)
            with api.db.pool.connection() as conn:
                query = "SELECT 1 FROM access_session WHERE shop=%s AND session_id=%s FOR KEY SHARE NOWAIT"
                assert conn.execute(query, (employee.shop, employee.session)).fetchone()
                with pytest.raises(LockNotAvailable), conn.transaction():
                    conn.execute(query, (second.shop, second.session))
            retry = pool.submit(people.delete, second)
        finally:
            finish.set()
        running.result(timeout=5)
        with pytest.raises(Forbidden, match="session"):
            retry.result(timeout=5)
    with api.db.pool.connection() as conn:
        assert conn.execute("SELECT count(*) n FROM job WHERE kind='purge'").fetchone()["n"] == 1
        assert (
            conn.execute("SELECT count(*) n FROM access_session WHERE role='shopper'").fetchone()[
                "n"
            ]
            == 0
        )
        assert (
            conn.execute("SELECT count(*) n FROM access_session WHERE role='support'").fetchone()[
                "n"
            ]
            == 1
        )
