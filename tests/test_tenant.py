import json
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime
from secrets import token_hex
from uuid import uuid4

import pytest
from psycopg import errors, sql

from fit.domain.outcomes import OrderEvent
from fit.repository.pg import PgUnit
from fit.service.access import Access, Credentials
from fit.service.analytics import Analytics
from fit.service.cases import ImportCatalog, Recommend
from fit.service.catalog import CatalogWorker
from fit.service.embed import Embed
from fit.service.monitoring import Monitoring
from fit.service.people import People, QualityPage
from fit.service.ports import Actor, Forbidden
from fit.settings import checked_url, database_url, shop_name
from ops.example import sample
from ops.privileges import ACCESS, grant
from ops.tenant import export, setup, suspend
from tests.conftest import ORIGIN, SYSTEM, WORKER
from tests.test_fit import anna


def test_registration_export_suspend(api, tmp_path):
    with api.db.pool.connection() as conn:
        setup(conn, "new", "admin1", ORIGIN)
        with pytest.raises(ValueError, match="existing"):
            setup(conn, "new", "admin1", ORIGIN)
    path = tmp_path / "inventory.jsonl"
    with api.db.pool.connection() as conn:
        export(conn, "sample", path)
    text = path.read_text()
    assert json.loads(text.splitlines()[0])["active_version"] == "c17"
    assert "B410-30-32" in text and "owner_id" not in text and "access_token" not in text
    assert path.stat().st_mode & 0o077 == 0
    with api.db.pool.connection() as conn:
        suspend(conn, "sample")
        suspend(conn, "sample")
    with pytest.raises(Forbidden):
        api.access.issue(SYSTEM, "customer", ORIGIN)
    assert api.client.get("/v1/profile", headers=api.headers).status_code == 403
    assert api.access.issue(replace(SYSTEM, shop="alt"), "customer", ORIGIN)


def test_environment_and_secrets(monkeypatch, tmp_path):
    f = tmp_path / "connection"
    monkeypatch.setenv("DATABASE_URL_FILE", str(f))
    monkeypatch.setenv("TF_ENV", "production")
    for dsn in ["", "sslmode=require host=store.example", "host=/tmp sslmode=verify-full"]:
        f.write_text(dsn)
        with pytest.raises(ValueError):
            database_url()
    f.write_text("host=store.example sslmode=verify-full")
    assert database_url() == f.read_text()
    for bad in (
        "http://store.example",
        "https://bad@store.example",
        "https://store.example:0",
        "https://store.example:67553",
        "https://store.example:",
        "https://store example",
        "https://store.example?a=1",
        "file:///tmp",
    ):
        with pytest.raises(ValueError):
            checked_url(bad)
    assert checked_url("https://store.example") == "https://store.example"
    for bad in ("other/", ".", "a." + "b" * 60, "é"):
        with pytest.raises(ValueError):
            shop_name(bad)
    monkeypatch.setenv("TF_ENV", "test")
    assert checked_url("http://127.0.0.1:8081").startswith("http")
    monkeypatch.setenv("TF_ENV", "dev")
    with pytest.raises(ValueError):
        database_url()


def test_runtime_roles(grid, files):
    with pytest.raises(RuntimeError, match="runtime database role"):
        grid.verify_role()
    with grid.pool.connection() as conn, conn.transaction(force_rollback=True):
        if not conn.execute(
            "SELECT rolcreaterole OR rolsuper AS allowed FROM pg_roles WHERE rolname=current_user"
        ).fetchone()["allowed"]:
            pytest.skip("CREATEROLE needed for role integration")
        roles = {key: "role_" + uuid4().hex for key in ACCESS}
        for key, name in roles.items():
            conn.execute(sql.SQL("CREATE ROLE {} NOLOGIN").format(sql.Identifier(name)))
            grant(conn, name, key)
        conn.execute("INSERT INTO storefront VALUES ('sample',%s)", (ORIGIN,))

        def change(role):
            conn.execute("RESET ROLE")
            conn.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(roles[role])))

        @contextmanager
        def tx(actor, *, consistent=False, revoking=False):
            with conn.transaction():
                conn.execute("SELECT set_config('app.shop',%s,true)", (actor.shop,))
                yield PgUnit(conn, actor)

        change("api")
        with tx(SYSTEM) as unit:
            unit.showcase.save(0, {"name": "demo"})
            assert unit.showcase.state(lock=True)["revision"] == 1
            assert unit.showcase.inventory()["variants"] == 3
            unit.office.invite("owner", "admin", uuid4().hex, None)
            assert unit.office.accounts()[0]["state"] == "invited"
        with tx(replace(SYSTEM, shop="alt")):
            assert not conn.execute("SELECT * FROM office_account").fetchall()
            assert not conn.execute("SELECT * FROM showcase").fetchall()
        use = Access(tx, {"sample": Credentials(token_hex(32), token_hex(32))})
        session = use.issue(SYSTEM, "test", ORIGIN)
        actor = Actor("sample", session["session_id"], "test", "shopper", True)
        Analytics(tx).visit(actor)
        People(tx).consent(actor, True, True, True)
        info = Recommend(tx).execute(actor, "one", anna())
        assert info["status"] == "compare"
        assert Recommend(tx).execute(actor, "one", anna()) == info
        admin = replace(actor, role="admin")
        assert Monitoring(tx).summary(admin)["usage"]["visits"] == 1
        with tx(actor) as unit:
            assert unit.events.record(
                OrderEvent(
                    "e",
                    "l",
                    "B410-30-32",
                    "purchase",
                    datetime.now(UTC),
                    decision_id=info["decision_id"],
                )
            )
            assert len(unit.operations.queue(QualityPage())["measurements"]) == 12
            unit.operations.configure(1, True, True, 30)
        job = ImportCatalog(tx, files).execute(SYSTEM, sample("40"))
        with tx(admin) as unit:
            stock = unit.inventory
            assert stock.busy()
            assert stock.rows("c17", "B410", 1)[0] == 2
            stock.remember({"columns": {}, "constants": {}})
            stock.stage(job, "c17", {"B410-30-32": 2}, stock.state(lock=True)["stamp"])
        People(tx).delete(actor)
        change("worker")
        with pytest.raises(errors.InsufficientPrivilege), conn.transaction():
            conn.execute("SELECT * FROM office_account")
        assert CatalogWorker(tx, files).run(WORKER)
        with tx(WORKER) as unit:
            unit.events.reconcile_daily()
            assert unit.profiles.purge() == 1
            unit.sessions.sweep()
        assert not Monitoring(tx).clean(WORKER, files)
        change("snapshot")
        with tx(WORKER) as unit:
            assert not unit.profiles.inputs()
            assert len(unit.events.until(datetime.now(UTC))) == 1
        change("finance")
        with pytest.raises(errors.InsufficientPrivilege), conn.transaction():
            conn.execute("SELECT * FROM profile")
        with tx(WORKER) as unit:
            assert not unit.monitoring.usage(
                datetime(2024, 1, 1).date(), datetime(2024, 2, 1).date()
            )["visits"]
        change("api")
        with tx(SYSTEM) as unit:
            assert unit.catalog.snapshot("B-410-blue").version == "c18"
            assert unit.stock.check("B410-30-32") == 2
            assert unit.inventory.recent()[0]["stock_applied"] == 1
            unit.inventory.activate("c17")
            assert unit.inventory.mapping() == {"columns": {}, "constants": {}}
            unit.showcase.publish(1, {"name": "demo"})
        guest = Embed(use)
        guest.check_origin("sample", ORIGIN)
        opened = guest.start("sample", ORIGIN, "B-410-blue")
        card = use.authenticate(opened["session"]["access_token"], ORIGIN)
        assert guest.compare(card, "control", anna())["status"] == "compare"
        assert guest.available(card, "B410-30-32")
        use.close(card)
        with tx(replace(SYSTEM, shop="alt")) as unit:
            assert not unit.catalog.snapshot("B-410-blue").items
            assert unit.inventory.mapping() is None


def test_factor_and_inference_credentials_are_scoped(tmp_path, monkeypatch):

    import pyotp

    from fit.factory import merchants

    def config():
        return {
            "integration_key": token_hex(32),
            "event_key": token_hex(32),
            "model_key": token_hex(32),
            "model_url": "https://model.example",
            "factors": {"operator": pyotp.random_base32()},
        }

    path = tmp_path / "shops"
    monkeypatch.setenv("TF_SHOPS_FILE", str(path))
    original, other = config(), config()
    path.write_text(json.dumps({"a": original, "b": other}))
    assert set(merchants()) == {"a", "b"}
    for change in (
        {"model_key": original["model_key"]},
        {"factors": original["factors"]},
        {"factors": {"operator": "short"}},
        {"factors": {"operator": "A" * 33}},
        {"factors": {"bad name": pyotp.random_base32()}},
    ):
        path.write_text(json.dumps({"a": original, "b": other | change}))
        with pytest.raises(ValueError):
            merchants()


def test_revoked_after_upload_before_enqueue(api, files, monkeypatch):
    old = files.put

    def disable(key, content):
        old(key, content)
        with api.db.pool.connection() as conn:
            conn.execute("UPDATE shop SET integration_enabled=false WHERE shop='sample'")

    monkeypatch.setattr(files, "put", disable)
    api.access.integration(SYSTEM)
    with pytest.raises(Forbidden, match="integration_disabled"):
        ImportCatalog(api.db.transaction, files).execute(SYSTEM, sample("41"))
    with api.db.pool.connection() as conn:
        assert conn.execute("SELECT count(*) n FROM job WHERE shop='sample'").fetchone()["n"] == 1
        assert (
            conn.execute("SELECT active_version FROM shop WHERE shop='sample'").fetchone()[
                "active_version"
            ]
            == "c17"
        )


def test_recheck_privileges_before_event_and_stock(api):
    from fit.service.cases import RecordOrderEvent, stock_update
    from fit.service.events import Outcomes

    event = OrderEvent("pending", "order", "B410-30-32", "purchase", datetime.now(UTC))
    api.access.integration(SYSTEM)
    with api.db.pool.connection() as conn:
        suspend(conn, "sample")
    with pytest.raises(Forbidden, match="integration_disabled"):
        RecordOrderEvent(api.db.transaction).execute(SYSTEM, event)
    with pytest.raises(Forbidden, match="integration_disabled"):
        stock_update(api.db.transaction, SYSTEM, event.sku, 1, event.occurred_at)
    with pytest.raises(Forbidden, match="integration_disabled"):
        Outcomes(api.db.transaction).reconcile(SYSTEM, event.occurred_at.date(), 1, True)
    with api.db.pool.connection() as conn:
        assert not conn.execute("SELECT 1 FROM stock").fetchone()
        assert not conn.execute("SELECT 1 FROM order_event").fetchone()
        assert not conn.execute("SELECT 1 FROM reconciliation").fetchone()


def test_session_issuance_holds_shop_until_commit(api):
    with api.db.transaction(SYSTEM) as tx:
        api.access.create(tx.sessions, SYSTEM, "customer", ORIGIN, "shopper")
        with api.db.pool.connection() as conn:
            query = "SELECT 1 FROM shop WHERE shop=%s FOR NO KEY UPDATE NOWAIT"
            assert conn.execute(query, ("alt",)).fetchone()
            with pytest.raises(errors.LockNotAvailable), conn.transaction():
                conn.execute(query, ("sample",))
