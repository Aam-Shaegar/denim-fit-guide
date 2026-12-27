import os
from contextlib import nullcontext
from secrets import token_hex
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.conninfo import make_conninfo

from fit.adapters.storage import PrivateDirectory
from fit.repository.pg import Database
from fit.service.access import Access, Credentials
from fit.service.cases import ImportCatalog, Recommend
from fit.service.catalog import CatalogWorker
from fit.service.ports import Actor
from fit.transport.http import create_app
from ops.example import sample
from ops.migrate import migrate

SYSTEM = Actor("sample", "system", "merchant", "integration")
WORKER = Actor("sample", "background", "jobs", "worker")


@pytest.fixture
def schema_dsn():
    base = os.getenv("TF_TEST_DSN")
    if not base:
        pytest.skip("set TF_TEST_DSN to run PostgreSQL tests")
    schema = "trial_" + uuid4().hex
    dsn = make_conninfo(base, options="-c search_path=" + schema)
    with psycopg.connect(base, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        try:
            yield dsn
        finally:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


@pytest.fixture
def database(schema_dsn):
    migrate(schema_dsn)
    migrate(schema_dsn)
    db = Database(schema_dsn)
    with db.pool:
        with db.pool.connection() as c:
            c.execute("INSERT INTO shop(shop,next_version) VALUES('sample',17),('alt',17)")
        yield db


@pytest.fixture
def files(tmp_path):
    return PrivateDirectory(tmp_path / "objects")


@pytest.fixture
def grid(database, files):
    ImportCatalog(database.transaction, files).execute(SYSTEM, sample())
    assert CatalogWorker(database.transaction, files).run(WORKER)
    return database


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
