import json
import os
import re
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

from fastapi.staticfiles import StaticFiles
from psycopg import OperationalError
from psycopg_pool import PoolTimeout

from fit.adapters.model import ModelClient
from fit.adapters.storage import S3, PrivateDirectory
from fit.repository.pg import Database
from fit.service.access import Access, Credentials
from fit.service.cases import ImportCatalog, Recommend
from fit.service.ports import Unavailable
from fit.settings import checked_url, database_url, isolated, shop_name
from fit.transport.http import create_app
from fit.transport.people import Domain


def storage():
    endpoint = os.getenv("TF_S3_ENDPOINT")
    if isolated() and not os.getenv("TF_BUCKET"):
        return PrivateDirectory(Path(os.environ["TF_DIRECTORY"]))
    if endpoint:
        checked_url(endpoint)
    inbox = os.getenv("TF_INBOX_KEY_FILE")
    return S3(
        os.environ["TF_BUCKET"], endpoint, Path(inbox).read_bytes().strip() if inbox else None
    )


def merchants():
    shops = {
        shop_name(name): Credentials(**raw)
        for name, raw in json.loads(Path(os.environ["TF_SHOPS_FILE"]).read_text()).items()
    }
    keys = [
        key
        for cfg in shops.values()
        for key in (
            cfg.integration_key,
            cfg.event_key,
            cfg.model_key,
            cfg.office_key,
            *(cfg.factors or {}).values(),
        )
        if key
    ]
    offices = [cfg.office_origin for cfg in shops.values() if cfg.office_origin is not None]
    for origin in offices:
        if not (isolated() and re.fullmatch(r"http://127\.0\.0\.1:[1-9][0-9]{0,4}", origin)):
            Domain(origin=origin, active=True)
        url = urlsplit(checked_url(origin))
        if url.port in (None, 443 if url.scheme == "https" else 80):
            canonical = url.hostname
        else:
            canonical = f"{url.hostname}:{url.port}"
        if origin != f"{url.scheme}://{canonical}":
            raise ValueError("canonical office origin required")
    if len(offices) != len(set(offices)):
        raise ValueError("distinct office origins required")
    if not shops or len(keys) != len(set(keys)):
        raise ValueError("shop credentials")
    return shops


def config():
    return Database(database_url()), merchants(), storage()


def app():
    database, shops, store = config()
    access = Access(database.transaction, shops)

    scorers = {}
    for name, cfg in shops.items():
        if cfg.model_url and cfg.model_key:
            checked_url(cfg.model_url)
            scorers[name] = ModelClient(cfg.model_url, cfg.model_key)

    @contextmanager
    def resources():
        try:
            with database.pool:
                if not isolated():
                    database.verify_role()
                yield
        finally:
            for scorer in scorers.values():
                scorer.close()

    def ready():
        try:
            with database.pool.connection() as conn:
                if not conn.execute(
                    "SELECT 1 FROM migration WHERE name=%s",
                    (max(Path("migrations").glob("*.sql")).name,),
                ).fetchone():
                    raise Unavailable("migrations")
        except (OperationalError, PoolTimeout) as e:
            raise Unavailable("database") from e

    server = create_app(
        access,
        Recommend(database.transaction, scorers),
        ImportCatalog(database.transaction, store),
        resources,
        ready,
    )
    if Path("dist/public").is_dir():
        server.mount("/public", StaticFiles(directory="dist/public"))
    if Path("dist/office/index.html").is_file():
        server.mount("/office", StaticFiles(directory="dist/office", html=True))
    return server
