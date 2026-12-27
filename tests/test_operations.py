from datetime import UTC, date, datetime
from secrets import token_hex

import pyotp
import pytest

from fit.domain.outcomes import OrderEvent
from fit.service.access import Credentials
from fit.service.monitoring import Monitoring, month, shift
from fit.service.ports import Forbidden
from tests.conftest import ORIGIN, PATH, RAW, SYSTEM, WORKER
from tests.test_orders import signed
from tests.test_people import token

URL = "/v1/admin/health"


def test_usage_once_and_cancellations(api):
    c = api.client
    admin = token(api, "admin")
    assert c.get(URL, headers=api.headers).status_code == 403
    assert c.get(URL, headers=token(api, "support")).status_code == 403
    assert c.get(URL, headers=admin).json()["usage"]["visits"] == 0
    for _ in range(2):
        c.post("/v1/visits", headers=api.headers).raise_for_status()
        c.post(PATH, headers=api.headers, json=RAW).raise_for_status()
        for kind in ("purchase", "cancel"):
            record = OrderEvent(
                kind,
                "line",
                "B410-29-32",
                kind,
                datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0),
            )
            signed(api, record).raise_for_status()
    assert c.post(PATH, headers=api.headers, json={}).status_code == 422
    c.post(
        PATH, headers=api.headers | {"Idempotency-Key": "other"}, json=RAW | {"style_id": "missing"}
    ).raise_for_status()
    result = c.get(URL, headers=admin).json()
    counts = result["usage"]
    assert (
        counts["visits"] == counts["successful"] == counts["comparisons"] == counts["refusals"] == 1
    )
    assert (
        counts["cancelled_units"] == counts["ordered_units"] == 1 and counts["delivered_units"] == 0
    )
    assert result["process"]["http_4xx"] >= 2 and result["process"]["http_2xx"] >= 8
    assert not c.get(URL, headers=token(api, "admin", shop="alt")).json()["usage"]["visits"]
    assert c.get(URL + "?month=2000-01-01", headers=admin).json()["usage"]["visits"] == 0
    assert month(date(2025, 12, 31)) == (date(2025, 12, 1), date(2026, 1, 1))
    assert shift([{"recent": 3, "previous": 0}]) is None
    assert shift([{"recent": 3, "previous": 1}, {"recent": 1, "previous": 3}]) == 0.5


def test_expiry(api, files):
    answer = api.client.post(PATH, headers=api.headers, json=RAW).json()
    url = "/v1/support/" + answer["decision_id"]
    support = token(api, "support")
    assert api.client.get(url, headers=support).is_success
    with api.db.pool.connection() as conn:
        conn.execute("UPDATE decision SET created_at=now()-interval '31 days'")
        key = conn.execute(
            "UPDATE job SET uploaded_at=now()-interval '25 hours' RETURNING object_key"
        ).fetchone()["object_key"]
    assert api.client.get(url, headers=support).status_code == 404
    assert files.get(key)
    service = Monitoring(api.db.transaction)
    with pytest.raises(Forbidden):
        service.clean(SYSTEM, files)
    assert service.clean(WORKER, files) and not service.clean(WORKER, files)
    with pytest.raises(FileNotFoundError):
        files.get(key)
    with api.db.pool.connection() as conn:
        row = conn.execute("SELECT sources,reason,expired FROM decision").fetchone()
        assert row == {"sources": [], "reason": None, "expired": True}
        assert conn.execute("SELECT count(*) n FROM catalog").fetchone()["n"] == 1


def test_revocation_between_auth_and_use(api):
    session = api.access.issue(SYSTEM, "revoked", ORIGIN)
    actor = api.access.authenticate(session["access_token"], ORIGIN)
    api.access.close(actor)
    with pytest.raises(Forbidden, match="session"), api.db.transaction(actor):
        pytest.fail("stale session")


def test_second_factor_throttle(api):
    secret = pyotp.random_base32()
    api.access.shops["sample"] = Credentials(token_hex(32), token_hex(32), {"staff": secret})
    with api.db.transaction(SYSTEM) as tx:
        tx.operations.role("staff", "support")
    otp = pyotp.TOTP(secret)
    for _ in range(5):
        with pytest.raises(Forbidden):
            api.access.staff(SYSTEM, "staff", ORIGIN, "wrong")
    with pytest.raises(Forbidden):
        api.access.staff(SYSTEM, "staff", ORIGIN, otp.now())
    with api.db.pool.connection() as conn:
        conn.execute("UPDATE staff SET login_window=now()-interval '6 minutes'")
    assert api.access.staff(SYSTEM, "staff", ORIGIN, otp.now())["role"] == "support"


def test_size_limit(api):
    endpoint = "/v1/imports"
    assert (
        api.client.post(
            endpoint, content=b"1", headers=api.merchant | {"Content-Length": "5000001"}
        ).status_code
        == 413
    )
    assert (
        api.client.post(
            endpoint,
            content=iter([b"abc"]),
            headers=api.merchant | {"Transfer-Encoding": "chunked"},
        ).status_code
        == 411
    )


def test_contract_price():
    from ops.billing import quote

    bands = [[0, 0], [1000, 12300], [3000, 21600]]
    assert [quote(n, bands) for n in (0, 1, 1000, 1001, 3000)] == [0, 12300, 12300, 21600, 21600]
    for count, table in [
        (3001, bands),
        (-1, bands),
        (0, []),
        (0, bands + [[1000, 0]]),
        (1, [[1, -5]]),
    ]:
        with pytest.raises(ValueError):
            quote(count, table)
