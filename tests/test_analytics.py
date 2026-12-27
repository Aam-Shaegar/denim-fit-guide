import csv
from datetime import UTC, datetime, timedelta

import pytest

from fit.domain.experiment import group, sample_size, wilson
from fit.domain.outcomes import OrderEvent
from fit.service.cases import ImportCatalog
from fit.service.catalog import CatalogWorker
from ops.example import sample
from ops.pilot import prepare
from tests.conftest import ORIGIN, PATH, RAW, SYSTEM, WORKER
from tests.test_orders import signed
from tests.test_people import token

URL = "/v1/analytics"
BEGIN = "/v1/experiments"
PLAN = {
    "code": "jan",
    "sd": 300,
    "minimum_effect": 40,
    "conversion_guard": 0.01,
    "cost_kopecks": 25,
}


def reconcile(api, delivered=0, complete=True):
    yesterday = datetime.now(UTC).date() - timedelta(days=1)
    return api.client.post(
        "/v1/reconcile",
        headers=api.merchant,
        json={"day": str(yesterday), "delivered": delivered, "complete": complete},
    )


def test_tf09(api):
    c = api.client
    analyst = token(api, "analyst")
    assert c.get(URL, headers=analyst).json()["experiment"] is None
    assert c.get(URL + ".csv", headers=analyst).status_code == 404
    prepare(api.db)
    prepare(api.db)
    result = c.get(URL, headers=analyst).json()["experiment"]
    assert result["plan"] == 883 and result["state"] == "closed"
    assert not result["preliminary"] and not result["eligible_for_review"]
    assert "volume" in result["holds"] and result["ci"][0] < 0 < result["ci"][1]
    widget, control = result["arms"]["widget"], result["arms"]["control"]
    assert (
        widget["opened"],
        widget["visitors"],
        widget["margin"],
        widget["profit_per_visitor"],
    ) == (40, 100, 12000, 120)
    assert (
        control["opened"],
        control["visitors"],
        control["margin"],
        control["profit_per_visitor"],
    ) == (0, 100, 10000, 100)
    assert widget["conversion"] == 0.4 and widget["size_rate"] == 0.10
    assert control["size_rate"] == 0.15 and result["gain"] == 20
    assert c.get(URL, headers=token(api, "support")).status_code == 403
    assert c.get(URL, headers=token(api, "analyst", shop="alt")).json()["experiment"] is None
    manager = token(api, "manager")
    report = c.get(URL, headers=manager).json()
    assert "experiment" not in report and len(report["batches"]) == 1
    row = report["batches"][0]
    assert (row["batch"], row["brand"], row["style"], row["size_returns"], row["delivered"]) == (
        "B04",
        "B",
        "B-410-blue",
        10,
        80,
    )
    assert row["ci"][0] < row["rate"] < row["ci"][1]
    assert c.get(URL + ".csv", headers=manager).status_code == 403
    export = c.get(URL + ".csv", headers=analyst)
    assert export.is_success and "visit_id" not in export.text and "sku" not in export.text
    rows = list(csv.DictReader(export.content.decode("utf-8-sig").splitlines(), delimiter=";"))
    assert [r["visitors"] for r in rows] == ["100", "100"]
    reconcile(api, complete=False).raise_for_status()
    assert "delayed" in c.get(URL, headers=analyst).json()["experiment"]["holds"]
    assert c.get(URL + ".csv", headers=analyst).status_code == 403


def test_assignment_freeze_and_stop(api, files):
    c = api.client
    admin = token(api, "admin")
    assert c.post("/v1/visits", headers=api.headers).json() == {"visit_id": None, "enabled": True}
    assert c.post(BEGIN, headers=admin, json=PLAN).status_code == 409
    prepare(api.db)
    assert c.post(BEGIN, headers=token(api, "analyst"), json=PLAN).status_code == 403
    assert c.post(BEGIN, headers=admin, json=PLAN | {"sd": 0}).status_code == 422
    assert c.post(BEGIN, headers=admin, json=PLAN).json() == {
        "code": "jan",
        "required_per_arm": 883,
    }
    assert c.post(BEGIN, headers=admin, json=PLAN).status_code == 409
    with api.db.transaction(WORKER) as tx:
        plan = tx.analysis.plan(True)
        assert plan["catalog_version"] == "c17"
    ImportCatalog(api.db.transaction, files).execute(SYSTEM, sample("40"))
    worker = CatalogWorker(api.db.transaction, files)
    assert not worker.run(WORKER)
    for arm in ("control", "widget"):
        owner = next(f"case-{i}" for i in range(1000) if group(plan["salt"], f"case-{i}")[1] == arm)
        session = api.access.issue(SYSTEM, owner, ORIGIN)
        headers = {
            "Authorization": "Bearer " + session["access_token"],
            "Idempotency-Key": "probe",
            "Origin": ORIGIN,
        }
        query = RAW | {"session_id": session["session_id"]}
        assert c.post(PATH, headers=headers, json=query).status_code == 403
        choice = c.post("/v1/visits", headers=headers).json()
        assert choice["enabled"] == (arm == "widget")
        assert c.post("/v1/visits", headers=token(api, "shopper", owner)).json() == choice
        assert c.post("/v1/visits/open", headers=headers).status_code == (
            204 if arm == "widget" else 403
        )
        assert c.post(PATH, headers=headers, json=query).status_code == (
            200 if arm == "widget" else 403
        )
    assert (
        signed(
            api, OrderEvent("bad", "bad", "sku", "purchase", datetime.now(UTC), visit_id="unknown")
        ).status_code
        == 404
    )
    assert signed(
        api,
        OrderEvent(
            "p", "l1", "B410-30-32", "purchase", datetime.now(UTC), visit_id=choice["visit_id"]
        ),
    ).is_success
    assert c.post(BEGIN + "/jan/stop", headers=admin).status_code == 204
    assert c.post(BEGIN + "/jan/stop", headers=admin).status_code == 409
    result = c.get(URL, headers=admin).json()["experiment"]
    assert result["preliminary"] and result["pending"] == 1
    assert result["arms"]["control"]["visitors"] == result["arms"]["widget"]["opened"] == 1
    assert (
        result["arms"]["control"]["opened"] == 0
        and result["arms"]["widget"]["profit_per_visitor"] == -0.25
    )
    assert worker.run(WORKER)
    assert c.get("/v1/grid/B-410-blue", headers=api.headers).json()["catalog_version"] == "c18"


def test_shutdown_interrupts_experiment(api):
    prepare(api.db)
    admin = token(api, "admin")
    api.client.post(BEGIN, headers=admin, json=PLAN).raise_for_status()
    settings = {"revision": 1, "retention_days": 30, "enabled": False, "integration_enabled": True}
    api.client.put("/v1/admin/settings", headers=admin, json=settings).raise_for_status()
    result = api.client.get(URL, headers=admin).json()["experiment"]
    assert result["state"] == "interrupted" and result["preliminary"]
    assert not api.client.post("/v1/visits", headers=api.headers).json()["enabled"]


def test_plan_and_uncertainty():
    assert sample_size(300, 40) == 883
    assert sample_size(300, 20) > sample_size(300, 40)
    with pytest.raises(ValueError):
        sample_size(0, 40)
    assert wilson(0, 0) == [0, 1] and wilson(0, 1)[1] > 0.75


def test_unknown_reasons_block_start(api):
    prepare(api.db)
    c = api.client
    admin = token(api, "admin")
    yesterday = datetime.now(UTC) - timedelta(days=2)
    for i in range(2):
        event = OrderEvent("unknown" + str(i), "line" + str(i), "sku", "return", yesterday)
        assert signed(api, event).is_success
    assert c.post(BEGIN, headers=admin, json=PLAN).json() == {"code": "reason_quality"}
    correction = OrderEvent(
        "fix", "line0", "sku", "correct", yesterday, corrects="unknown0", reason="size"
    )
    assert signed(api, correction).is_success
    assert c.post(BEGIN, headers=admin, json=PLAN).is_success


def test_resume_local_example(api):
    from ops.pilot import resume_example

    prepare(api.db)
    with api.db.pool.connection() as conn:
        conn.execute("UPDATE reconciliation SET day=current_date-4 WHERE day=current_date-1")
    signed(
        api,
        OrderEvent(
            "lab-yesterday",
            "line-lab",
            "B410-30-32",
            "delivery",
            datetime.now(UTC) - timedelta(days=1),
        ),
    ).raise_for_status()
    with api.db.transaction(WORKER) as tx:
        tx.events.reconcile_daily()
        assert not tx.events.current()
    resume_example(api.db)
    resume_example(api.db)
    with api.db.transaction(WORKER) as tx:
        assert tx.events.current()
    with api.db.pool.connection() as conn:
        row = conn.execute(
            "SELECT delivered,expected FROM reconciliation WHERE day=current_date-1"
        ).fetchone()
        assert row == {"delivered": 1, "expected": 1}
