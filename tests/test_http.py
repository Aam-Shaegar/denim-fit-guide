from contextlib import nullcontext
from secrets import token_hex
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from fit.service.access import Access, Credentials
from fit.service.cases import ImportCatalog, Recommend
from fit.service.catalog import CatalogWorker
from fit.transport.http import create_app
from ops.example import sample
from tests.conftest import WORKER

ORIGIN = "https://shop.example"
PATH = "/v1/recommendations"
RAW = {
    "session_id": "s_205",
    "style_id": "B-410-blue",
    "reference": {"waist_flat_cm": 39, "inseam_cm": 81},
    "preference": "same",
}


@pytest.fixture
def api(grid, files):
    key = token_hex(32)
    access = Access(
        grid.transaction,
        {
            "sample": Credentials(key, token_hex(32)),
            "alt": Credentials(token_hex(32), token_hex(32)),
        },
    )
    with grid.pool.connection() as conn:
        conn.execute("INSERT INTO storefront VALUES ('sample',%s),('alt',%s)", (ORIGIN, ORIGIN))
    rec = Recommend(grid.transaction)
    app = create_app(
        access, rec, ImportCatalog(grid.transaction, files), nullcontext, grid.pool.check
    )
    with TestClient(app) as c:
        merchant = {"X-Shop": "sample", "X-Store-Key": key}
        with patch("fit.service.access.uuid4", return_value=SimpleNamespace(hex="205")):
            res = c.post("/v1/sessions", json={"owner": "v1", "origin": ORIGIN}, headers=merchant)
        assert res.status_code == 200, res.status_code
        headers = {
            "Authorization": "Bearer " + res.json()["access_token"],
            "Idempotency-Key": "K7",
            "Origin": ORIGIN,
        }
        yield SimpleNamespace(
            client=c, headers=headers, merchant=merchant, access=access, rec=rec, db=grid, app=app
        )


def test_tf01_tf03(api):
    c = api.client
    r = c.post(PATH, json=RAW, headers=api.headers)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["status"] == "compare" and data["model_version"] is None
    assert [(x["sku"], x["waist_delta_cm"], x["inseam_delta_cm"]) for x in data["candidates"]] == [
        ("B410-30-32", 0.5, 0),
        ("B410-29-32", -1.5, 0),
    ]
    assert "hip_fit" in data["unknown"] and "probability" not in r.text
    invalid = RAW | {"reference": RAW["reference"] | {"unit": "kg"}}
    r = c.post(PATH, json=invalid, headers=api.headers | {"Idempotency-Key": "K8"})
    assert r.status_code == 422 and "decision_id" not in r.text and "39" not in r.text
    assert c.post(PATH, json=RAW | {"preference": "looser"}, headers=api.headers).status_code == 409
    assert c.get("/ready").is_success
    assert (
        c.get("/v1/grid/A-205", headers=api.headers).json()["items"][0]["garment"]["waist"]["mm"]
        == 390
    )


def test_tf06(api, files):
    api.rec.identify = lambda: "d_812"
    c = api.client
    first = c.post(PATH, json=RAW, headers=api.headers).json()
    assert (
        c.post(
            "/v1/imports", content=sample("44"), headers=api.merchant | {"Content-Type": "text/csv"}
        ).status_code
        == 202
    )
    assert CatalogWorker(api.db.transaction, files).run(WORKER)
    assert c.get("/v1/grid/B-410-blue", headers=api.headers).json()["catalog_version"] == "c18"
    second = c.post(PATH, json=RAW, headers=api.headers).json()
    assert (
        first == second and second["decision_id"] == "d_812" and second["catalog_version"] == "c17"
    )
    with api.db.pool.connection() as conn:
        assert conn.execute("SELECT count(*) n FROM decision").fetchone()["n"] == 1
    assert c.delete("/v1/session", headers=api.headers).status_code == 204
    assert c.post(PATH, json=RAW, headers=api.headers).status_code == 403
    with api.db.pool.connection() as conn:
        assert conn.execute("SELECT count(*) n FROM replay").fetchone()["n"] == 0


def test_origins_limits_and_select(api):
    c, h = api.client, api.headers
    assert (
        c.post(PATH, json=RAW, headers=h | {"Origin": "https://other.example"}).status_code == 403
    )
    assert c.post(PATH, json=RAW | {"session_id": "wrong"}, headers=h).status_code == 403
    assert (
        c.post(
            "/v1/sessions",
            headers=api.merchant,
            json={"owner": "v1", "origin": "https://other.example"},
        ).status_code
        == 403
    )
    url = "/v1/stock/B410-30-32"
    for count, day in [(4, 2), (0, 3), (8, 1)]:
        assert (
            c.put(
                url,
                headers=api.merchant,
                json={"quantity": count, "observed_at": f"2026-01-0{day}T01:00Z"},
            ).status_code
            == 204
        )
        assert c.get(url, headers=h).json()["available"] == (count == 4)
    api.access.limit = 0
    assert c.get(url, headers=h).status_code == 429


def test_variants(api):
    h = api.headers
    r = api.client.post(
        PATH, json=RAW | {"reference": RAW["reference"] | {"cut": "wide"}}, headers=h
    ).json()
    assert r["status"] == "need_input" and r["required_measurement"] == "hip_flat_cm"
    r = api.client.post(
        PATH, json=RAW | {"style_id": "missing"}, headers=h | {"Idempotency-Key": "K8"}
    ).json()
    assert r["status"] == "abstain" and r["reason"]
    schema = api.client.get("/openapi.json").json()["paths"][PATH]["post"]["responses"]["200"][
        "content"
    ]["application/json"]["schema"]
    assert len(schema["oneOf"]) == 4 and schema["discriminator"]["propertyName"] == "status"


def test_schema_file():
    from pathlib import Path

    from ops.schema import schema

    assert Path("docs/api/openapi.json").read_text() == schema()
