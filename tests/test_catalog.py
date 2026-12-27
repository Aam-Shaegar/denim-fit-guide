import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from unittest.mock import patch

import pytest
from cryptography.fernet import Fernet
from moto import mock_aws

from fit.adapters.storage import S3
from fit.repository.pg import PgCatalogRepository
from fit.service.cases import ImportCatalog, Recommend
from fit.service.catalog import CatalogWorker, parse
from fit.service.ports import Conflict, Unavailable
from ops.example import sample
from tests.conftest import SYSTEM, WORKER
from tests.test_cases import SHOPPER
from tests.test_fit import anna


def test_catalog_error_boundary():
    rows = sample().decode().splitlines()
    for change in (("cm", "kg"), ("2099", "2019"), ("37.5", "NaN")):
        result, errors = parse("sample", "\n".join([rows[0], rows[1].replace(*change)]).encode())
        assert not result and len(errors) == 1
    result, errors = parse("sample", (sample().decode() + "\n" + rows[1]).encode("cp1251"))
    assert len(result) == 2 and len(errors) == 2
    assert parse("sample", b"x")[1][0].reason == "header"


def test_repeated_csv_and_rollback(database, files):
    use = ImportCatalog(database.transaction, files)
    run = CatalogWorker(database.transaction, files)
    content = sample() + b"\nwrong;row"
    assert use.execute(SYSTEM, content) == use.execute(SYSTEM, content)
    assert run.run(WORKER) and not run.run(WORKER)
    with database.pool.connection() as conn:
        for name in ("catalog", "job", "issue"):
            assert conn.execute("SELECT COUNT(*) AS n FROM " + name).fetchone()["n"] == 1
    use.execute(SYSTEM, sample("40"))
    original = PgCatalogRepository.publish

    def interrupt(*args):
        original(*args)
        raise RuntimeError("interrupted")

    with patch.object(PgCatalogRepository, "publish", interrupt), pytest.raises(RuntimeError):
        run.run(WORKER)
    with database.transaction(SHOPPER) as u:
        assert u.catalog.snapshot(anna().style_id).version == "c17"
    with database.pool.connection() as conn:
        assert conn.execute("SELECT count(*) n FROM catalog").fetchone()["n"] == 1
        conn.execute("UPDATE job SET ready_at=now()")
    assert run.run(WORKER)
    with database.transaction(SHOPPER) as u:
        assert u.catalog.snapshot(anna().style_id).version == "c18"


def test_parallel_claim_and_scope(grid, files):
    def call(i):
        return Recommend(grid.transaction).execute(SHOPPER, "key", anna())

    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(call, range(16)))
    assert len({r["decision_id"] for r in results}) == 1
    with pytest.raises(Conflict):
        Recommend(grid.transaction).execute(SHOPPER, "key", replace(anna(), preference="closer"))
    alt = replace(SHOPPER, shop="alt")
    ImportCatalog(grid.transaction, files).execute(replace(SYSTEM, shop="alt"), sample("41"))
    assert CatalogWorker(grid.transaction, files).run(replace(WORKER, shop="alt"))
    result = Recommend(grid.transaction).execute(alt, "key", anna())
    assert result["decision_id"] != results[0]["decision_id"]
    assert result["candidates"][0]["waist_delta_cm"] == -1.5


def test_lease_fence(database, files):
    ImportCatalog(database.transaction, files).execute(SYSTEM, sample())
    with database.transaction(WORKER) as tx:
        first = tx.catalog.lease()
    with database.pool.connection() as conn:
        conn.execute("UPDATE job SET ready_at=now()")
    with database.transaction(WORKER) as tx:
        second = tx.catalog.lease()
        assert second.attempt == first.attempt + 1
        with pytest.raises(Conflict):
            tx.catalog.publish(first, [], [])


def storage_contract(store):
    store.put("sample/incoming/file", sample())
    assert store.get("sample/incoming/file") == sample()
    store.delete("sample/incoming/file")
    from uuid import uuid4

    key = "sample/registry/test-" + uuid4().hex
    try:
        store.put_once(key, b"a")
        store.put_once(key, b"a")
        with pytest.raises(Conflict):
            store.put_once(key, b"b")
        assert store.get(key) == b"a"
    finally:
        store.delete(key)
    with pytest.raises((Unavailable, FileNotFoundError)):
        store.get("sample/incoming/file")


def test_storage(files):
    storage_contract(files)
    with pytest.raises(ValueError):
        files.get("../not-allowed")
    with mock_aws():
        store = S3("denim-check")
        store.client.create_bucket(Bucket=store.bucket)
        storage_contract(store)


def test_inbox_encryption(tmp_path, monkeypatch):
    from fit.factory import storage

    key = tmp_path / "key"
    key.write_bytes(Fernet.generate_key())
    monkeypatch.setenv("TF_INBOX_KEY_FILE", str(key))
    monkeypatch.setenv("TF_BUCKET", "denim-check")
    monkeypatch.delenv("TF_S3_ENDPOINT", raising=False)
    with mock_aws():
        store = storage()
        store.client.create_bucket(Bucket=store.bucket)
        storage_contract(store)
        plain = S3(store.bucket)
        obj = "sample/incoming/file"
        store.put_once(obj, sample())
        store.put_once(obj, sample())
        raw = plain.get(obj)
        assert sample() not in raw and store.get(obj) == sample()
        second = "other/incoming/file"
        plain.put(second, raw)
        with pytest.raises(Unavailable, match="integrity"):
            store.get(second)
        plain.put(obj, sample())
        with pytest.raises(Unavailable, match="integrity"):
            store.get(obj)
        store.put("sample/registry/model", sample())
        assert plain.get("sample/registry/model") == sample()


def test_real_s3(database):
    if not os.getenv("TF_TEST_S3"):
        pytest.skip("set TF_TEST_S3 for a dedicated S3 bucket")
    store = S3("denim-check", os.environ["TF_TEST_S3"], Fernet.generate_key())
    storage_contract(store)
    ImportCatalog(database.transaction, store).execute(SYSTEM, sample())
    assert CatalogWorker(database.transaction, store).run(WORKER)


def test_scoped_rls_and_constraints(grid):
    from uuid import uuid4

    from psycopg import errors, sql

    with grid.pool.connection() as conn:
        with pytest.raises(errors.ForeignKeyViolation), conn.transaction():
            conn.execute(
                "INSERT INTO measurement VALUES('alt','c17','B410-30-32','rise',200,5,'flat_v1','test')"
            )
        if not conn.execute(
            "SELECT rolcreaterole OR rolsuper AS allowed FROM pg_roles WHERE rolname=current_user"
        ).fetchone()["allowed"]:
            pytest.skip("CREATEROLE is required to exercise non-owner RLS")
        role = sql.Identifier("rls_" + uuid4().hex)
        schema = sql.Identifier(conn.execute("SELECT current_schema() AS name").fetchone()["name"])
        with conn.transaction(force_rollback=True):
            conn.execute(sql.SQL("CREATE ROLE {} NOLOGIN").format(role))
            conn.execute(sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(schema, role))
            conn.execute(sql.SQL("GRANT SELECT ON shop,variant TO {}").format(role))
            conn.execute(sql.SQL("SET LOCAL ROLE {}").format(role))
            assert not conn.execute("SELECT * FROM shop").fetchall()
            conn.execute("SELECT set_config('app.shop','alt',true)")
            assert conn.execute("SELECT shop FROM shop").fetchall() == [{"shop": "alt"}]
            assert conn.execute("SELECT count(*) AS n FROM variant").fetchone()["n"] == 0


def test_catalog_illegal_controls_and_ambiguous_grid(database, files):
    header, line, other, retained = sample().decode().splitlines()
    variants = [
        line.replace("B04", "bad\x00batch"),
        line.replace("B-410-blue", "path/part"),
        line.replace("straight", "    "),
        line.replace("straight", "unknown"),
        line.replace("37.5", "1e-2"),
    ]
    content = "\n".join([header, *variants, retained]).encode()
    items, errors = parse("sample", content)
    assert [v.sku for v in items] == ["A205-29-32"]
    assert len(errors) == len(variants) and all("\x00" not in p.batch for p in errors)
    ImportCatalog(database.transaction, files).execute(SYSTEM, content)
    assert CatalogWorker(database.transaction, files).run(WORKER)
    with database.transaction(SHOPPER) as tx:
        assert tx.catalog.snapshot("A-205").items
    for changed in (other.replace(";B;W/L", ";A;W/L"), other.replace(";blue;", ";red;")):
        items, errors = parse("sample", "\n".join([header, line, changed, retained]).encode())
        assert len(items) == 1 and len(errors) == 2
        assert {e.reason for e in errors} == {"ambiguous_style"}
