import base64
from dataclasses import replace

import pytest

from fit.service.cases import ImportCatalog
from fit.service.catalog import CatalogWorker
from ops.example import sample
from tests.conftest import ORIGIN, RAW, SYSTEM, WORKER
from tests.test_office import HOST
from tests.test_office import office as office
from tests.test_people import token

SHOW = "/v1/admin/showcase"
PREVIEW = SHOW + "/preview"
DEPLOY = SHOW + "/deploy"
THEME = {
    "name": "Пример",
    "headline": "Подберите размер",
    "button": "Сравнить размеры",
    "intro": "Снимите мерки со своих джинсов.",
    "accent": "#3341cc",
    "rounded": 12,
    "unit": "cm",
    "support_url": "https://shop.example/help",
    "privacy_url": None,
    "logo": {
        "width": 1,
        "height": 1,
        "pixels": base64.b64encode(bytes((12, 40, 255, 255))).decode(),
    },
}
QUERY = {k: v for k, v in RAW.items() if k != "session_id"}


def deploy(client, state, action="publish", **options):
    return client.post(
        DEPLOY,
        json={
            "revision": state["revision"],
            "settings_revision": state["settings_revision"],
            "action": action,
            **options,
        },
    )


def draft(client, state, **edits):
    return client.put(SHOW, json={"revision": state["revision"], "theme": THEME | edits})


def preview(client, state, **edits):
    return client.post(PREVIEW, json={"revision": state["revision"], "query": QUERY | edits})


@pytest.fixture
def studio(api, office):
    from fastapi.testclient import TestClient

    return TestClient(api.app, headers=token(api, "admin"))


def stocked(api):
    with api.db.pool.connection() as conn:
        conn.execute("INSERT INTO stock(shop,sku,quantity) VALUES('sample','B410-30-32',1)")


def test_lifecycle_and_preview_isolation(api, studio):
    initial = studio.get(SHOW).json()
    assert initial["revision"] == 0 and not initial["draft"] and initial["domains"] == [ORIGIN]
    assert initial["inventory"] == {"variants": 3, "styles": 2, "in_stock": 0, "example": "A-205"}
    assert initial["origin"] == HOST
    assert not preview(studio, initial).json()["verified"]
    one = draft(studio, initial).json()
    assert one["draft"] == THEME and one["revision"] == 1 and one["live"] is None
    assert draft(studio, initial).status_code == 409
    assert deploy(studio, one).json()["code"] == "preview_required"
    stocked(api)
    sample1 = preview(studio, one).json()
    assert sample1["verified"] and sample1["available"] == ["B410-30-32"]
    assert sample1["result"]["candidates"][0]["waist_delta_cm"] == 0.5
    with api.db.pool.connection() as db:
        assert not db.execute("SELECT * FROM decision").fetchall()
        assert not db.execute("SELECT * FROM replay").fetchall()
        assert not db.execute("SELECT * FROM usage_day").fetchall()
        assert "reference" not in str(db.execute("SELECT * FROM audit").fetchall())
    live = deploy(studio, one).json()
    assert live["live"] == THEME and live["visible"] and live["previous"] is None
    assert deploy(studio, one).status_code == 409
    assert deploy(studio, live, "rollback").status_code == 409
    newer = draft(studio, live, accent="#441234", rounded=0, unit="in", logo=None).json()
    assert newer["live"] == THEME and not newer["verified"]
    assert deploy(studio, newer).status_code == 409
    assert preview(studio, newer).json()["verified"]
    published = deploy(studio, newer).json()
    assert published["live"]["accent"] == "#441234" and published["previous"] == THEME
    restored = deploy(studio, published, "rollback").json()
    assert restored["live"] == THEME and restored["draft"] == published["live"]
    paused = deploy(studio, restored, "pause").json()
    assert not paused["visible"] and paused["live"] == THEME
    assert deploy(studio, paused, "resume").json()["visible"]
    assert not api.client.get(SHOW, headers=token(api, "admin", shop="alt")).json()["draft"]


def test_catalog_domains_and_visibility(api, studio, files):
    stocked(api)
    first = draft(studio, {"revision": 0}).json()
    assert preview(studio, first).json()["verified"]
    with api.db.pool.connection() as db:
        db.execute("UPDATE stock SET quantity=0")
    assert deploy(studio, first).json()["code"] == "preview_required"
    with api.db.pool.connection() as db:
        db.execute("UPDATE stock SET quantity=1")
    ImportCatalog(api.db.transaction, files).execute(SYSTEM, sample("40"))
    CatalogWorker(api.db.transaction, files).run(WORKER)
    assert not studio.get(SHOW).json()["verified"]
    assert deploy(studio, first).json()["code"] == "preview_required"
    assert preview(studio, first).json()["verified"]
    with api.db.pool.connection() as db:
        db.execute("UPDATE shop SET enabled=false,revision=revision+1 WHERE shop='sample'")
    assert deploy(studio, first).json()["code"] == "revision"
    next_state = studio.get(SHOW).json()
    assert deploy(studio, next_state).json()["code"] == "disabled"
    assert deploy(studio, next_state, enable=True).json()["enabled"]
    current = studio.get(SHOW).json()
    with api.db.pool.connection() as db:
        db.execute("""INSERT INTO experiment(shop,code,salt,state,catalog_version,policy_version,
            required_per_arm,conversion_guard,cost_kopecks)
            VALUES('sample','example','seed','running','c18','p3',2,0.2,0)""")
    assert deploy(studio, current).json()["code"] == "experiment"
    assert not deploy(studio, current, "pause").json()["visible"]
    with api.db.pool.connection() as db:
        db.execute("UPDATE experiment SET state='closed'")
    api.access.shops["sample"] = replace(
        api.access.shops["sample"], office_origin=None, office_key=None
    )
    assert deploy(studio, studio.get(SHOW).json(), "resume").json()["code"] == "domain_required"


def test_invalid_theme_and_permissions(api, studio):
    for role in ["shopper", "support", "technologist", "manager", "analyst"]:
        assert api.client.get(SHOW, headers=token(api, role)).status_code == 403
    for changes in [
        {"logo": {"width": 2, "height": 3, "pixels": "A="}},
        {"logo": {"width": 1, "height": 2, "pixels": "AA=="}},
        {"logo": {"width": 257, "height": 1, "pixels": "AAAA"}},
        {"accent": "red;"},
        {"rounded": -1},
        {"rounded": 29},
        {"name": "   "},
        {"intro": "hello\nworld"},
        {"unit": "mm"},
        {"support_url": "javascript:alert(1)"},
        {"privacy_url": "https://shop.example?key=sample"},
        {"privacy_url": "https://username@shop.example"},
        {"privacy_url": "http://shop.example"},
        {"role": "admin"},
    ]:
        assert draft(studio, {"revision": 0}, **changes).status_code == 422
    assert not studio.get(SHOW).json()["draft"]
    assert (
        preview(studio, {"revision": 0}, style_id="missing").json()["result"]["status"] == "abstain"
    )
