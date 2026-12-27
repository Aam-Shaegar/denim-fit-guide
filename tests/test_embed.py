import pytest
from fastapi.testclient import TestClient

from fit.service.cases import ImportCatalog
from fit.service.catalog import CatalogWorker
from ops.example import sample
from tests.conftest import ORIGIN, RAW, SYSTEM, WORKER
from tests.test_office import HOST
from tests.test_office import office as office
from tests.test_people import token
from tests.test_showcase import SHOW, THEME, deploy, draft, preview, stocked
from tests.test_showcase import studio as studio

START = "/embed/start"
COMPARE = "/embed/compare"
END = "/embed/session"
STOCK = "/embed/stock/"
STYLE = {"style_id": RAW["style_id"]}


@pytest.fixture
def store(api, studio):
    stocked(api)
    saved = draft(studio, {"revision": 0}).json()
    assert preview(studio, saved).json()["verified"]
    assert deploy(studio, saved).is_success
    return TestClient(api.app, base_url=HOST, headers={"origin": ORIGIN})


def guest(store):
    result = store.post(START, json=STYLE)
    assert result.status_code == 200
    assert "set-cookie" not in result.headers
    assert result.headers["access-control-allow-origin"] == ORIGIN
    assert "access-control-allow-credentials" not in result.headers
    assert result.json()["theme"] == THEME
    session = result.json()["session"]
    assert session["role"] == "guest"
    return {
        "Authorization": "Bearer " + session["access_token"],
        "Idempotency-Key": "try1",
    }, RAW | {"session_id": session["session_id"]}


def test_read_only_guest_scoping_and_replay(api, store):
    headers, body = guest(store)
    assert store.get("/v1/profile", headers=headers).status_code == 403
    assert store.get("/v1/admin", headers=headers).status_code == 403
    assert store.post("/v1/recommendations", headers=headers, json=body).status_code == 403
    assert store.post(COMPARE, json=body, headers=token(api, "shopper")).status_code == 403
    assert store.post(COMPARE, json=RAW, headers=headers).status_code == 403
    assert (
        store.post(COMPARE, json=body | {"style_id": "A-205"}, headers=headers).status_code == 403
    )
    check = store.post(COMPARE, headers=headers, json=body)
    assert check.is_success
    data = check.json()
    assert data["method"] == "measurements" and data["status"] == "compare"
    assert data["candidates"][0]["sku"] == "B410-30-32"
    assert store.post(COMPARE, headers=headers, json=body).json() == data
    assert (
        store.post(COMPARE, headers=headers, json=body | {"preference": "closer"}).status_code
        == 409
    )
    assert store.get(STOCK + "B410-30-32", headers=headers).json()["available"]
    with api.db.pool.connection() as conn:
        conn.execute("INSERT INTO stock(shop,sku,quantity) VALUES('sample','A205-29-32',8)")
        row = conn.execute("SELECT visits,compared FROM usage_day").fetchone()
        assert row["visits"] == row["compared"] == 1
        assert not conn.execute("SELECT * FROM history_link").fetchall()
        assert not conn.execute("SELECT * FROM training_input").fetchall()
    assert not store.get(STOCK + "A205-29-32", headers=headers).json()["available"]
    assert store.delete(END, headers=headers).status_code == 204
    assert store.post(COMPARE, json=body, headers=headers).status_code == 403
    with api.db.pool.connection() as conn:
        assert not conn.execute("SELECT * FROM embed_context").fetchall()


def test_cross_origin_checks_and_no_cookies(api, store):
    preflight = {
        "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "authorization,content-type,idempotency-key",
    }
    response = store.options(COMPARE, headers=preflight)
    assert response.status_code == 204 and response.headers["Access-Control-Allow-Origin"] == ORIGIN
    assert "Origin" in response.headers["Vary"]
    assert store.options(STOCK + "sku", headers=preflight).status_code == 403
    assert store.options("/v1/admin", headers=preflight).status_code == 405
    for changes in (
        {"Origin": "https://unknown.example"},
        {"Origin": HOST},
        {"Host": "invalid.example"},
        {"Origin": "null"},
        {"X-Fit-Office": "1"},
        {"Cookie": "x=y"},
    ):
        invalid = store.post(START, json=STYLE, headers=changes)
        assert invalid.status_code == 403
        assert "access-control-allow-origin" not in invalid.headers
    assert store.post(START, json={"style_id": "missing"}).status_code == 404
    assert api.client.post(HOST + START, json=STYLE).status_code == 403
    assert store.post(START, json=STYLE, headers=token(api, "admin")).status_code == 403
    headers, body = guest(store)
    assert (
        store.post(COMPARE, json=body, headers=headers | {"Host": "other.example"}).status_code
        == 403
    )


def test_new_version_pause_and_experiment_fail_closed(api, studio, store, files):
    headers, body = guest(store)
    active = studio.get(SHOW).json()
    paused = deploy(studio, active, "pause").json()
    assert store.post(START, json=STYLE).status_code == 403
    assert store.get(STOCK + "B410-30-32", headers=headers).status_code == 403
    resumed = deploy(studio, paused, "resume").json()
    assert store.post(COMPARE, headers=headers, json=body).status_code == 403
    guest(store)
    changed = draft(studio, resumed, name="Другой пример").json()
    assert store.post(START, json=STYLE).json()["theme"] == THEME
    assert preview(studio, changed).json()["verified"]
    assert deploy(studio, changed).is_success
    assert store.post(COMPARE, headers=headers, json=body).status_code == 403
    current = store.post(START, json=STYLE).json()["session"]
    headers = {"Authorization": "Bearer " + current["access_token"]}
    ImportCatalog(api.db.transaction, files).execute(SYSTEM, sample("40"))
    CatalogWorker(api.db.transaction, files).run(WORKER)
    assert store.get(STOCK + "B410-30-32", headers=headers).status_code == 403
    with api.db.pool.connection() as db:
        db.execute("""INSERT INTO experiment(shop,code,salt,state,catalog_version,policy_version,
            required_per_arm,conversion_guard,cost_kopecks)
            VALUES('sample','example','seed','running','c18','p3',2,0.2,0)""")
    assert store.post(START, json=STYLE).json()["code"] == "experiment"


def test_catalog_rollback_does_not_restore_guests(api, studio, store, files):
    before, request = guest(store)
    with api.db.pool.connection() as conn:
        original = conn.execute("SELECT active_version FROM shop WHERE shop='sample'").fetchone()[
            "active_version"
        ]
    ImportCatalog(api.db.transaction, files).execute(SYSTEM, sample("41"))
    assert CatalogWorker(api.db.transaction, files).run(WORKER)
    assert store.post(COMPARE, headers=before, json=request).status_code == 403
    current = studio.get(SHOW).json()["catalog_version"]
    studio.post(
        "/v1/admin/catalog/restore", json={"base": current, "version": original}
    ).raise_for_status()
    assert store.post(COMPARE, headers=before, json=request).status_code == 403
    recent, query = guest(store)
    assert store.post(COMPARE, headers=recent, json=query).status_code == 200
    with api.db.pool.connection() as conn:
        conn.execute("UPDATE shop SET enabled=false WHERE shop='sample'")
        conn.execute("UPDATE shop SET enabled=true WHERE shop='sample'")
    assert store.post(COMPARE, headers=recent, json=query).status_code == 403
    guest(store)


def test_connection_report_is_scoped_to_card_site_and_permission(api, studio, store):
    path = SHOW + "/connections"
    partner = "https://second.example"
    assert studio.put("/v1/admin/domains", json={"origin": partner, "active": True}).is_success
    for role in ("support", "analyst", "technologist", "manager", "shopper"):
        assert api.client.get(path, params=STYLE, headers=token(api, role)).status_code == 403
    assert studio.get(path, params={"style_id": "x y"}).status_code == 422
    assert studio.get(path, params={"style_id": "unknown"}).json()["code"] == "grid"

    def report(status, query=STYLE):
        response = studio.get(path, params=query)
        response.raise_for_status()
        state = studio.get(SHOW).json()
        assert response.headers["cache-control"] == "no-store"
        assert response.json() == {
            "sites": {ORIGIN: status, partner: "idle"},
            "revision": state["revision"],
            "settings_revision": state["settings_revision"],
            "catalog_version": state["catalog_version"],
        }

    report("idle")
    headers, body = guest(store)
    assert store.get(path, params=STYLE, headers=headers).status_code == 403
    report("opened")
    assert store.post(COMPARE, json=body, headers=headers).is_success
    other, _ = guest(store)
    report("compared")
    report("idle", {"style_id": "A-205"})
    assert (
        api.client.get(path, params=STYLE, headers=token(api, "admin", shop="alt")).status_code
        == 409
    )
    with api.db.pool.connection() as conn:
        conn.execute(
            "UPDATE replay SET expires_at=now() WHERE session_id=%s", (body["session_id"],)
        )
    report("opened")
    assert store.delete(END, headers=other).is_success
    with api.db.pool.connection() as conn:
        conn.execute(
            "UPDATE access_session SET expires_at=now() WHERE session_id=%s", (body["session_id"],)
        )
    report("idle")
    guest(store)
    report("opened")
    paused = deploy(studio, studio.get(SHOW).json(), "pause").json()
    assert studio.get(path, params=STYLE).status_code == 409
    assert deploy(studio, paused, "resume").is_success
    report("idle")
    guest(store)
    with api.db.pool.connection() as db:
        db.execute("""INSERT INTO experiment(shop,code,salt,state,catalog_version,policy_version,
            required_per_arm,conversion_guard,cost_kopecks)
            VALUES('sample','example','seed','running','c17','p3',2,0.2,0)""")
    assert studio.get(path, params=STYLE).json()["code"] == "experiment"
