import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
from contextlib import contextmanager, nullcontext
from pathlib import Path
from time import sleep

from cryptography.fernet import Fernet
from psycopg.conninfo import make_conninfo

from fit.factory import config
from fit.service.cases import ImportCatalog
from fit.service.catalog import CatalogWorker
from fit.service.ports import Actor
from ops.example import sample
from ops.migrate import migrate
from ops.pilot import prepare, resume_example


def setup(state: Path, origin: str, *, office_origin: str | None = None):
    secrets_path = state / "shops.json"
    os.environ.update(
        TF_ENV="development",
        TF_SHOP_LIST="sample",
        TF_SHOPS_FILE=str(secrets_path),
        TF_DIRECTORY=str(state / "objects"),
        TF_ORIGIN=origin,
    )
    if secrets_path.exists():
        shops = json.loads(secrets_path.read_text())
    else:
        shops = {
            "sample": {
                "integration_key": secrets.token_urlsafe(36),
                "event_key": secrets.token_urlsafe(36),
            }
        }
    if office_origin:
        shops["sample"].update(office_origin=office_origin)
        shops["sample"].setdefault("office_key", Fernet.generate_key().decode())
    with tempfile.NamedTemporaryFile(dir=state, delete=False, mode="w") as private:
        json.dump(shops, private)
    os.replace(private.name, secrets_path)
    database, _, files = config()
    migrate(os.environ["DATABASE_URL"])
    with database.pool:
        with database.pool.connection() as conn:
            conn.execute(
                "INSERT INTO shop(shop,next_version) VALUES('sample',17) ON CONFLICT DO NOTHING"
            )
            for site in (origin, office_origin):
                if site:
                    conn.execute(
                        "INSERT INTO storefront VALUES ('sample',%s) ON CONFLICT DO NOTHING",
                        (site,),
                    )
            conn.execute(
                "INSERT INTO stock(shop,sku,quantity) VALUES ('sample','B410-29-32',6),('sample','B410-30-32',4) ON CONFLICT DO NOTHING"
            )
            first = conn.execute(
                "SELECT active_version IS NULL AS first FROM shop WHERE shop='sample'"
            ).fetchone()["first"]
        if first:
            ImportCatalog(database.transaction, files).execute(
                Actor("sample", "server", "shop", "integration"), sample()
            )
            CatalogWorker(database.transaction, files).run(
                Actor("sample", "worker", "jobs", "worker")
            )

        prepare(database)
        resume_example(database)


def executable(name):
    for folder in (
        "/opt/homebrew/opt/postgresql@18/bin",
        "/usr/local/opt/postgresql@18/bin",
        "/usr/lib/postgresql/18/bin",
        "/Applications/Postgres.app/Contents/Versions/latest/bin",
    ):
        if (path := Path(folder) / name).is_file():
            return str(path)
    return shutil.which(name) or name


@contextmanager
def cluster(state: Path):
    database = state / "pg"
    pg_ctl = [executable("pg_ctl"), "-D", str(database)]
    with tempfile.TemporaryDirectory(prefix="denim-", dir="/tmp") as sockets:
        if not (database / "PG_VERSION").exists():
            subprocess.run(
                [
                    executable("initdb"),
                    "-D",
                    str(database),
                    "-U",
                    "denim",
                    "--auth-local=trust",
                    "--auth-host=reject",
                    "--locale=C",
                    "--encoding=UTF8",
                    "--no-instructions",
                ],
                check=True,
                stdout=subprocess.DEVNULL,
            )
        subprocess.run(
            [
                *pg_ctl,
                "-l",
                str(state / "pg.log"),
                "-o",
                f"-h '' -p 5432 -k {sockets} -c unix_socket_permissions=0700",
                "start",
            ],
            check=True,
            stdout=subprocess.DEVNULL,
        )
        dsn = make_conninfo(host=sockets, user="denim", dbname="postgres", port=5432)
        try:
            yield dsn
        finally:
            subprocess.run([*pg_ctl, "stop", "-m", "fast"], check=True, stdout=subprocess.DEVNULL)


def launch():
    if os.getenv("TF_ENV", "development") != "development":
        raise ValueError("development only")
    if os.getenv("TF_BUCKET") or os.getenv("DATABASE_URL_FILE"):
        raise ValueError("unset TF_BUCKET and DATABASE_URL_FILE for the local storefront")
    if not Path("dist/index.html").exists():
        raise SystemExit("npm ci && npm run build")
    label = os.getenv("TF_LAB_NAME", "lab")
    if not re.fullmatch(r"[a-z0-9_-]{1,48}", label):
        raise ValueError("local lab name")
    state = (Path(".state") / label).resolve()
    state.mkdir(parents=True, mode=0o700, exist_ok=True)
    shop_port = int(os.getenv("TF_PORT", "8741"))
    api_port = int(os.getenv("TF_API_PORT", "8742"))
    if shop_port == api_port:
        raise ValueError("separate ports required")
    os.environ["TF_API"] = f"http://127.0.0.1:{api_port}"
    origin = f"http://127.0.0.1:{shop_port}"
    processes = []
    target = nullcontext(os.environ["TF_LAB_DSN"]) if "TF_LAB_DSN" in os.environ else cluster(state)
    with target as dsn:
        os.environ["DATABASE_URL"] = dsn
        try:
            setup(state, origin, office_origin=os.environ["TF_API"])
            for module, port in (("fit.factory:app", api_port), ("ops.storefront:app", shop_port)):
                processes.append(
                    subprocess.Popen(
                        [
                            sys.executable,
                            "-m",
                            "uvicorn",
                            module,
                            "--factory",
                            "--host",
                            "127.0.0.1",
                            "--port",
                            str(port),
                            "--no-access-log",
                        ]
                    )
                )
            processes.append(subprocess.Popen([sys.executable, "-m", "ops.worker"]))
            print("Витрина", origin, flush=True)
            while all(p.poll() is None for p in processes):
                sleep(1)
            raise SystemExit("Остановился процесс витрины. Проверьте порты и журнал запуска.")
        except KeyboardInterrupt:
            print("Остановка витрины")
        finally:
            for process in processes:
                if process.poll() is None:
                    process.terminate()
            for process in processes:
                process.wait(timeout=10)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    launch()
