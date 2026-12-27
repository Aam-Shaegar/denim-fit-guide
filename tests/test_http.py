from fit.service.catalog import CatalogWorker
from ops.example import sample
from tests.conftest import PATH, RAW, WORKER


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
    challenge = api.client.get("/v1/profile")
    assert challenge.status_code == 401 and challenge.json() == {"code": "authentication"}
    assert challenge.headers["WWW-Authenticate"] == "Bearer"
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
    import json
    from pathlib import Path

    from ops.schema import schema

    assert Path("docs/api/openapi.json").read_text() == schema()
    spec = json.loads(schema())
    for path, methods in spec["paths"].items():
        for operation in methods.values():
            replies = operation["responses"]
            for status, reply in replies.items():
                if status in ("200", "201", "202") and not path.endswith(".csv"):
                    assert reply["content"]["application/json"]["schema"], path
            assert replies["422"]["content"]["application/json"]["schema"]["$ref"].endswith(
                "/Failure"
            )
    diagnosis = spec["components"]["schemas"]["Diagnostic"]["properties"]
    assert set(diagnosis) == {
        "decision_id",
        "catalog_version",
        "policy_version",
        "model_version",
        "status",
        "method",
        "reason",
        "fallback",
        "created_at",
    }


def test_reject_unsafe_fields_and_coercion(api):
    c, h = api.client, api.headers
    invalid = c.post(PATH, json=RAW | {"private-extra-field": "unknown"}, headers=h)
    assert invalid.status_code == 422 and "private-extra-field" not in invalid.text
    for bad in ({"allow_partial": "true"}, {"allow_partial": 1}):
        assert c.post(PATH, json=RAW | bad, headers=h).status_code == 422
    assert c.put("/v1/profile/consent", json={"store": "yes"}, headers=h).status_code == 422
    bad = {"label": "a\x00b", "reference": RAW["reference"]}
    assert c.put("/v1/profile/items", json=bad, headers=h).status_code == 422
    with api.db.pool.connection() as conn:
        assert not conn.execute("SELECT * FROM profile").fetchall()


def test_documented_request_response(api):
    import json
    import re
    from pathlib import Path

    examples = re.findall(
        r"\x60{3}json\n(.*?)\n\x60{3}", Path("docs/api/README.md").read_text(), re.S
    )
    query, answer = map(json.loads, examples)
    api.rec.identify = lambda: "d_812"
    received = api.client.post(PATH, headers=api.headers, json=query)
    assert received.status_code == 200 and received.json() == answer


def test_database_unavailable_and_transaction_rollback(api):
    from unittest.mock import patch

    from psycopg import OperationalError
    from psycopg_pool import PoolClosed, PoolTimeout

    from fit.repository.pg import PgDecisionStore

    with patch.object(PgDecisionStore, "complete", side_effect=OperationalError("internal detail")):
        failed = api.client.post(PATH, headers=api.headers, json=RAW)
        assert failed.status_code == 503 and failed.json() == {"code": "database"}
    assert api.client.post(PATH, headers=api.headers, json=RAW).is_success
    for problem in (PoolClosed, PoolTimeout):
        with patch.object(api.db.pool, "connection", side_effect=problem("private")):
            unavailable = api.client.get("/v1/profile", headers=api.headers)
            assert unavailable.status_code == 503 and unavailable.json() == {"code": "database"}
