import os
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo

from fit.adapters.storage import PrivateDirectory
from fit.repository.pg import Database
from fit.service.cases import ImportCatalog
from fit.service.catalog import CatalogWorker
from fit.service.ports import Actor
from ops.example import sample
from ops.migrate import migrate

SYSTEM = Actor("sample", "system", "merchant", "integration")
WORKER = Actor("sample", "background", "jobs", "worker")


@pytest.fixture
def database():
    base = os.getenv("TF_TEST_DSN")
    if not base:
        pytest.skip("set TF_TEST_DSN to run PostgreSQL tests")
    schema = "trial_" + uuid4().hex
    dsn = make_conninfo(base, options="-c search_path=" + schema)
    with psycopg.connect(base, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        try:
            migrate(dsn)
            migrate(dsn)
            db = Database(dsn)
            with db.pool:
                with db.pool.connection() as c:
                    c.execute("INSERT INTO shop(shop,next_version) VALUES('sample',17),('alt',17)")
                yield db
        finally:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


@pytest.fixture
def files(tmp_path):
    return PrivateDirectory(tmp_path / "objects")


@pytest.fixture
def grid(database, files):
    ImportCatalog(database.transaction, files).execute(SYSTEM, sample())
    assert CatalogWorker(database.transaction, files).run(WORKER)
    return database
