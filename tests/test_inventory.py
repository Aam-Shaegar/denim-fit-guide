import base64

import pytest
from fastapi.testclient import TestClient

from fit.domain.fit import SizeError
from fit.service.catalog import CatalogWorker
from fit.service.sheet import read_sheet, suggest, transform
from ops.example import sample
from tests.conftest import WORKER
from tests.test_people import token

CAT = "/v1/admin/catalog"
COL = CAT + "/columns"
PRE = CAT + "/preview"
SUB = CAT + "/import"
STOCK = CAT + "/stock"
BACK = CAT + "/restore"


def feed(waist="40", encoding="cp1251", delimiter=";", quantity=7):
    text = (
        sample(waist, include_reference=False).decode().replace("sku;style_id;", "Артикул;Модель;")
    )
    rows = text.replace("waist;", "Мой пояс;").replace("inseam;", "Внутренний шов;").splitlines()
    result = [row + ";" + (str(quantity) if i else "Остаток") for i, row in enumerate(rows)]
    return "\r\n".join(result).replace(";", delimiter).encode(encoding)


def upload(content: bytes):
    return {"content": base64.b64encode(content).decode()}


@pytest.fixture
def admin(api):
    return TestClient(api.app, headers=token(api, "admin"))


def mapped(admin, content=None):
    raw = upload(content or feed())
    result = admin.post(COL, json=raw)
    assert result.status_code == 200
    mapping = result.json()["mapping"]
    mapping["columns"]["waist"] = "Мой пояс"
    return raw | {"mapping": mapping}


def confirm(admin, source):
    response = admin.post(PRE, json=source)
    assert response.status_code == 200
    return source | {"receipt": response.json()["changes"]["receipt"], "replace": True}


def test_sheet_aliases_constants_and_limits():
    for delimiter in (";", ",", "\t"):
        sheet = read_sheet(feed(delimiter=delimiter))
        assert sheet.delimiter == delimiter and sheet.encoding == "Windows-1251"
        mapping, reused = suggest(sheet, None)
        assert not reused and mapping["columns"]["sku"] == "Артикул"
        with pytest.raises(SizeError, match="mapping"):
            transform("shop", sheet, mapping)
        mapping["columns"]["waist"] = "Мой пояс"
        del mapping["columns"]["unit"]
        mapping["constants"]["unit"] = "cm"
        submission = transform("shop", sheet, mapping)
        assert submission.count == 2 and not submission.problems
        assert submission.variants[1].garment.waist.mm == 400
        assert submission.quantities["B410-30-32"] == 7
        mapping["columns"]["waist"] = "Внутренний шов"
        with pytest.raises(SizeError, match="mapping"):
            transform("shop", sheet, mapping)
    sheet = read_sheet(
        feed().decode("cp1251").replace("straight", "Прямой").replace("cm", "СМ").encode()
    )
    mapping, _ = suggest(sheet, None)
    mapping["columns"]["waist"] = "Мой пояс"
    assert transform("shop", sheet, mapping).variants[0].garment.waist.mm == 375
    for invalid in [
        b"",
        b"bad",
        b"x;x\n1;2",
        b"sku;size\n",
        b"a;b\n\x00",
        b"a;b\n" + b"1;2\n" * 20001,
    ]:
        with pytest.raises(SizeError):
            read_sheet(invalid)


def test_confirm_import_stale_stock_and_restore(api, admin, files):
    initial = admin.get(CAT).json()
    assert initial["total"] == 3 and initial["version"] == "c17"
    source = mapped(admin)
    review = admin.post(PRE, json=source).json()
    delta = review["changes"]
    assert (delta["removed_sample"], delta["stock_updates"]) == (["A205-29-32"], 2)
    assert review["sample"][0]["waist_mm"] == 375
    assert (
        admin.post(SUB, json=source | {"receipt": delta["receipt"]}).json()["code"]
        == "confirm_removal"
    )
    request = confirm(admin, source)
    changed = mapped(admin, feed(waist="42"))
    assert admin.post(SUB, json=request | changed).json()["code"] == "preview_changed"
    accepted = admin.post(SUB, json=request)
    assert accepted.status_code == 202 and accepted.json()["job_id"]
    assert admin.post(SUB, json=request).json()["code"] == "import_running"
    assert admin.get(CAT).json()["busy"]
    assert admin.post(BACK, json={"base": "c17", "version": "c15"}).status_code == 409
    updated = {
        "version": "c17",
        "updates": [{"sku": "B410-30-32", "quantity": 0, "previous": None}],
    }
    assert admin.put(STOCK, json=updated).status_code == 204
    assert CatalogWorker(api.db.transaction, files).run(WORKER)
    live = admin.get(CAT).json()
    assert live["version"] == "c18" and live["total"] == 2
    assert live["jobs"][0]["stock_kept"] == live["jobs"][0]["stock_applied"] == 1
    assert [r["quantity"] for r in live["items"]] == [7, 0]
    assert admin.post(COL, json=upload(feed())).json()["reused"]
    assert admin.put(STOCK, json=updated).status_code == 409
    restore = {"base": "c18", "version": "c17"}
    assert (
        api.client.post(BACK, headers=token(api, "technologist"), json=restore).status_code == 403
    )
    assert admin.post(BACK, json=restore).status_code == 204
    assert admin.post(BACK, json=restore).status_code == 409
    restored = admin.get(CAT, params={"search": "B410-30"}).json()
    assert restored["total"] == 1 and restored["items"][0]["quantity"] == 0
    assert restored["items"][0]["waist_mm"] == 395
    again = admin.post(SUB, json=confirm(admin, source))
    assert again.json() == {"version": "c18", "job_id": None}
    assert not CatalogWorker(api.db.transaction, files).run(WORKER)


def test_validation_preview_is_atomic_and_private(api, admin):
    for content, reason in [
        (feed(quantity=-1), "quantity"),
        (feed(quantity=1000001), "quantity"),
        (feed(waist="0"), "length"),
        (feed(waist="3e3"), "length"),
        (feed().replace(b"2099", b"2000"), "inactive"),
        (feed().replace(b"flat_v1", b"body"), "method"),
        (feed().replace(b"cm", b"kg"), "unit"),
        (feed().replace(b"30-32", b"29-32"), "duplicate"),
        (feed() + b"\nmissing;column", "columns"),
    ]:
        raw = mapped(admin, content)
        result = admin.post(PRE, json=raw).json()
        assert result["errors"] > 0 and result["changes"] is None
        assert result["issues"][0]["reason"] == reason
        assert admin.post(SUB, json=raw | {"receipt": "0" * 64}).status_code == 422
    assert admin.get(CAT).json()["version"] == "c17"
    assert admin.post(COL, json={"content": "!!!!"}).status_code == 422
    assert admin.get(CAT, params={"page": 0}).status_code == 422
    assert admin.get(CAT, params={"search": "\0"}).status_code == 422
    assert not admin.get(CAT, params={"page": 2}).json()["items"]
    for role in ["shopper", "support", "analyst", "manager"]:
        assert api.client.get(CAT, headers=token(api, role)).status_code == 403
        assert (
            api.client.post(COL, json=upload(feed()), headers=token(api, role)).status_code == 403
        )
    tech = token(api, "technologist")
    assert api.client.post(COL, json=upload(feed(encoding="utf-8-sig")), headers=tech).is_success
    assert not api.client.get(CAT, headers=token(api, "admin", shop="alt")).json()["items"]


def test_bulk_updates_detect_stale_review_and_conflicting_writer(api, admin):
    job = confirm(admin, mapped(admin))
    first = {"sku": "B410-29-32", "quantity": 1000000, "previous": None}
    second = {"sku": "B410-30-32", "quantity": 0, "previous": None}

    def adjust(*rows):
        return admin.put(STOCK, json={"version": "c17", "updates": list(rows)})

    assert adjust(first, first).status_code == 422
    assert adjust(first, second | {"sku": "missing"}).status_code == 409
    assert adjust(first).status_code == 204
    assert admin.post(SUB, json=job).json()["code"] == "preview_changed"
    assert adjust(first | {"quantity": 100}, second).json()["code"] == "stock_changed"
    data = admin.get(CAT, params={"search": "B410"}).json()["items"]
    assert [r["quantity"] for r in data] == [1000000, None]
    assert (
        adjust(first | {"quantity": 9, "previous": data[0]["observed_at"]}, second).status_code
        == 204
    )
    with api.db.pool.connection() as conn:
        conn.execute("""INSERT INTO experiment(shop,code,salt,state,catalog_version,policy_version,
            required_per_arm,conversion_guard,cost_kopecks)
            VALUES('sample','example','seed','running','c17','p3',2,0.2,0)""")
    assert admin.post(SUB, json=confirm(admin, mapped(admin))).json()["code"] == "experiment"
    assert admin.post(BACK, json={"base": "c17", "version": "c18"}).json()["code"] == "experiment"
