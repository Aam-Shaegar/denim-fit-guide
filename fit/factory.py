import json
import os
from contextlib import contextmanager
from pathlib import Path

from psycopg import OperationalError
from psycopg.conninfo import conninfo_to_dict
from psycopg_pool import PoolTimeout

from fit.adapters.storage import S3, PrivateDirectory
from fit.repository.pg import Database
from fit.service.access import Access, Credentials
from fit.service.cases import ImportCatalog, Recommend
from fit.service.ports import Unavailable
from fit.transport.http import create_app


def config():
    shops = {
        name: Credentials(**raw)
        for name, raw in json.loads(Path(os.environ["TF_SHOPS_FILE"]).read_text()).items()
    }
    mode = os.environ.get("TF_ENV", "production")
    if mode not in {"development", "staging", "production", "test"}:
        raise ValueError("environment")
    dsn = os.environ["DATABASE_URL"]
    endpoint = os.getenv("TF_S3_ENDPOINT")
    if mode in {"production", "staging"} and (
        conninfo_to_dict(dsn).get("sslmode") != "verify-full"
        or (endpoint and not endpoint.startswith("https://"))
    ):
        raise ValueError("verified TLS required")
    if mode in {"development", "test"} and not os.getenv("TF_BUCKET"):
        store = PrivateDirectory(Path(os.environ["TF_DIRECTORY"]))
    else:
        store = S3(os.environ["TF_BUCKET"], endpoint)
    return Database(dsn), shops, store


def app():
    database, shops, store = config()
    access = Access(database.transaction, shops)

    @contextmanager
    def resources():
        with database.pool:
            yield

    def ready():
        try:
            with database.pool.connection() as conn:
                conn.execute("SELECT 1 FROM migration LIMIT 1")
        except (OperationalError, PoolTimeout) as e:
            raise Unavailable("database") from e

    return create_app(
        access,
        Recommend(database.transaction),
        ImportCatalog(database.transaction, store),
        resources,
        ready,
    )
