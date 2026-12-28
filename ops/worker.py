import logging
import os
import sys
from pathlib import Path
from time import sleep, time

HEARTBEAT = Path("/tmp/denim-worker-live")


def healthy(path: Path):
    try:
        return 0 <= time() - path.stat().st_mtime < 90
    except FileNotFoundError:
        return False


def run():
    from fit.factory import storage
    from fit.repository.pg import Database
    from fit.service.catalog import CatalogWorker
    from fit.service.monitoring import Monitoring
    from fit.service.ports import Actor
    from fit.settings import database_url, isolated, shop_list

    db, shops, store = Database(database_url()), shop_list(), storage()
    worker = CatalogWorker(db.transaction, store)
    monitoring = Monitoring(db.transaction)
    with db.pool:
        if not isolated():
            db.verify_role()
        while True:
            busy = False
            successful = True
            for shop in shops:
                actor = Actor(shop, "worker", "jobs", "worker")
                try:
                    with db.transaction(actor) as tx:
                        tx.sessions.sweep()
                        tx.events.reconcile_daily()
                        busy = bool(tx.profiles.purge()) or busy
                    busy = worker.run(actor) or busy
                    busy = monitoring.clean(actor, store) or busy
                except Exception as exc:
                    successful = False
                    logging.error("worker %s %s", shop, type(exc).__name__)
            if successful and os.getenv("TF_HEARTBEAT") == "1":
                HEARTBEAT.touch(mode=0o600)
            if not busy:
                sleep(2)


if __name__ == "__main__":
    if sys.argv[1:] == ["health"]:
        sys.exit(0 if healthy(HEARTBEAT) else 1)
    run()
