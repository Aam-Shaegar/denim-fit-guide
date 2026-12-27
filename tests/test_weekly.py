import json
from datetime import UTC, datetime, timedelta

import pytest

from fit.domain.outcomes import OrderEvent
from ml.dataset import CUTS, synthetic
from ops.artifacts import save_snapshot
from ops.pilot import prepare as demo
from ops.weekly import candidate, growth, prepare
from tests.conftest import PATH, RAW, WORKER
from tests.test_analytics import BEGIN, PLAN, reconcile
from tests.test_orders import signed
from tests.test_people import token


def test_blocked_and_small(api, files):
    now = datetime.now(UTC)
    args = (api.db, files, "sample", now - timedelta(days=7), now, 1)
    with pytest.raises(ValueError, match="reconciliation"):
        prepare(*args)
    demo(api.db)
    assert prepare(*args)["state"] == "waiting"
    admin = token(api, "admin")
    api.client.post(BEGIN, headers=admin, json=PLAN).raise_for_status()
    with pytest.raises(ValueError, match="experiment"):
        prepare(*args)
    api.client.post(BEGIN + "/jan/stop", headers=admin).raise_for_status()
    assert prepare(*args)["new_chains"] == 0
    entry = OrderEvent("late", "late", "B410-30-32", "delivery", now - timedelta(days=1))
    signed(api, entry).raise_for_status()
    with pytest.raises(ValueError, match="reconciliation"):
        prepare(*args)
    reconcile(api, 1).raise_for_status()
    assert prepare(*args)["state"] == "waiting"


def test_snapshot_cohort_removal(api, files, monkeypatch):
    monkeypatch.setenv("TF_ENV", "test")
    h = api.headers
    api.client.put(
        "/v1/profile/consent", headers=h, json={"store": True, "training": True}
    ).raise_for_status()
    body = RAW | {"reference": RAW["reference"] | {"hip_flat_cm": 50, "rise_cm": 27}}
    identity = api.client.post(PATH, headers=h, json=body).json()["decision_id"]
    now = datetime.now(UTC)
    contact = now - timedelta(days=22)
    with api.db.pool.connection() as conn:
        conn.execute("UPDATE profile SET consent_at=%s", (contact - timedelta(hours=1),))
        conn.execute("UPDATE training_input SET captured_at=%s", (contact,))
    for i, kind in enumerate(("purchase", "delivery", "feedback")):
        fields = {}
        if not i:
            fields = {"new_customer": True, "new_collection": False}
        if i == 2:
            fields = {"ratings": {"waist": "fits"}, "voluntary_pair": True}
        signed(
            api,
            OrderEvent(
                "event" + str(i),
                "source",
                "B410-30-32",
                kind,
                contact + timedelta(days=i + 1),
                decision_id=identity,
                **fields,
            ),
        ).raise_for_status()
    reconcile(api).raise_for_status()
    when = datetime.now(UTC)
    result = prepare(api.db, files, "sample", when - timedelta(days=7), when, 1)
    assert result["state"] == "ready" and result["new_chains"] == 1 and result["new_ratings"] == 1
    obj = json.loads(files.get("sample/slices/" + result["digest"]))
    assert obj["chain"] != "source" and obj["request"] != identity and obj["synthetic_source"]
    assert obj["new_customer"] and obj["fitting"] and not obj["collection"]
    assert len(obj["candidates"]) == 2 and obj["ratings"] == {"waist": "fits"}
    with api.db.pool.connection() as conn:
        conn.execute("UPDATE training_input SET captured_at=%s", (contact + timedelta(days=2),))
    assert prepare(api.db, files, "sample", when - timedelta(days=7), when, 1)["state"] == "waiting"
    with api.db.pool.connection() as conn:
        conn.execute("UPDATE training_input SET captured_at=%s", (contact,))
    api.client.delete("/v1/profile", headers=h).raise_for_status()
    assert prepare(api.db, files, "sample", when - timedelta(days=7), when, 1)["state"] == "waiting"
    with api.db.transaction(WORKER) as tx:
        assert tx.profiles.purge() == 1


def test_approved_slice_roundtrip(files, tmp_path):
    rows = synthetic(1250)
    key = save_snapshot(files, "sample", rows)
    summary = growth(rows, CUTS[1])
    assert summary["new_chains"] and summary["new_ratings"] > summary["new_chains"]
    args = files, "sample", key.split("/")[-1], CUTS, {"Z"}, tmp_path / "candidate"
    result = candidate(*args)
    assert result["source"] == "synthetic" and not result["screen_gate"]
    files.put(key, b"corrupt")
    with pytest.raises(ValueError, match="snapshot"):
        candidate(*args)
