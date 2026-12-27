import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from time import time

import pytest

from fit.domain.outcomes import OrderEvent, OutcomeBuilder
from fit.service.events import Outcomes, signature
from tests.conftest import PATH, RAW, WORKER
from tests.test_cases import SHOPPER

T = datetime(2025, 1, 1, tzinfo=UTC)


def event(identity, kind, line, day=0, **fields):
    return OrderEvent(identity, line, "sku-" + line, kind, T + timedelta(days=day), **fields)


def events():
    return [
        event("a1", "purchase", "a", order_id="o", style_id="s"),
        event("a2", "delivery", "a", 1),
        event("a3", "open", "a", 3),
        event("a4", "feedback", "a", 4, ratings={"waist": "fits", "hip": "tight"}),
        event("b1", "purchase", "b"),
        event("b2", "cancel", "b", 1),
        event("c1", "delivery", "c", 1),
        event("c2", "return", "c", 2, reason="color"),
        event("d1", "exchange", "d", 18, exchange_parent_id="a", reason="size"),
        event("d2", "delivery", "d", 20),
    ]


def test_tf08():
    build = OutcomeBuilder().build_as_of
    samples = events()
    assert not build(samples, T + timedelta(days=17, microseconds=-1))
    first = build(samples, T + timedelta(days=17))
    assert (
        [x.line_id for x in first] == ["c"]
        and first[0].reasons == {"color": 1}
        and not first[0].size_returns
    )
    second = {r.line_id: r for r in build(samples, T + timedelta(days=18))}
    assert set(second) == {"a", "c"} and second["a"].size_returns == 1
    assert second["a"].replacements == ("d",) and second["a"].ratings == {
        "waist": "fits",
        "hip": "tight",
    }
    last = {x.line_id: x for x in build(samples, T + timedelta(days=40))}
    assert last["d"].chain == "a" and last["d"].ratings == {} and last["d"].size_returns == 0
    changed = event(
        "c3", "correct", "c", 3, corrects="c2", reason="size", received_at=T + timedelta(days=50)
    )
    assert build([*samples, changed], T + timedelta(days=18)) == list(second.values())
    assert sum(x.size_returns for x in build([*samples, changed], T + timedelta(days=50))) == 2


def test_quantities_unknown_and_cycle():
    build = OutcomeBuilder().build_as_of
    samples = [event("a", "delivery", "a", quantity=2, window_days=1), event("b", "return", "a", 1)]
    outcome = build(samples, T + timedelta(days=3))[0]
    assert (outcome.delivered, outcome.unknown, outcome.size_returns) == (2, 1, 0)
    bad = [
        event("c", "exchange", "b", 1, exchange_parent_id="a"),
        event("d", "exchange", "a", 2, exchange_parent_id="b"),
    ]
    with pytest.raises(ValueError, match="cycle"):
        build([samples[0], *bad], T + timedelta(days=4))


def signed(api, entry, stamp=None, bad=False):
    from dataclasses import asdict

    obj = asdict(entry)
    obj.pop("received_at")
    raw = json.dumps(obj, default=str).encode()
    clock = stamp or int(time())
    value = signature(api.access.shops["sample"].event_key, "sample", clock, raw)
    return api.client.post(
        "/v1/events",
        content=raw,
        headers={
            "X-Shop": "sample",
            "Content-Type": "application/json",
            "X-Timestamp": str(clock),
            "X-Signature": "bad" if bad else value,
        },
    )


def test_signed_repeat_and_history(api):
    assert signed(api, events()[0], bad=True).status_code == 403
    assert signed(api, events()[0], int(time()) - 310).status_code == 403
    assert signed(api, events()[0], 10**400).status_code == 403
    assert api.client.put(
        "/v1/profile/consent", headers=api.headers, json={"store": True, "history": True}
    ).is_success
    answer = api.client.post(PATH, headers=api.headers, json=RAW).json()
    samples = events()
    samples[0] = replace(samples[0], decision_id=answer["decision_id"])
    for row in samples:
        assert signed(api, row).json() == {"created": True}
        assert signed(api, row).json() == {"created": False}
    assert signed(api, replace(samples[0], quantity=8)).status_code == 409
    assert (
        signed(api, replace(samples[-2], event_id="x", exchange_parent_id="absent")).status_code
        == 404
    )
    assert (
        signed(
            api, replace(samples[-2], event_id="y", exchange_parent_id="d", line_id="a")
        ).status_code
        == 409
    )
    with api.db.transaction(SHOPPER) as tx:
        assert tx.decisions.hip_rating() == "tight"
    rows = Outcomes(api.db.transaction).build(WORKER, datetime.now(UTC))
    assert sum(x.size_returns for x in rows) == 1 and len(rows) == 3
    with api.db.transaction(WORKER) as tx:
        tx.events.reconcile_daily()
    result = api.client.post(
        "/v1/reconcile",
        headers=api.merchant,
        json={"day": "2025-01-02", "delivered": 2, "complete": True},
    )
    assert result.json()["delivered"] == 2
    assert api.client.put(
        "/v1/profile/consent", headers=api.headers, json={"store": True, "history": False}
    ).is_success
    with api.db.transaction(SHOPPER) as tx:
        assert tx.decisions.hip_rating() is None
