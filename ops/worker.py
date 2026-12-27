import logging
from time import sleep

from fit.factory import storage
from fit.repository.pg import Database
from fit.service.catalog import CatalogWorker
from fit.service.monitoring import Monitoring
from fit.service.ports import Actor
from fit.settings import database_url, isolated, shop_list


def run():
    db, shops, store = Database(database_url()), shop_list(), storage()
    worker = CatalogWorker(db.transaction, store)
    monitoring = Monitoring(db.transaction)
    with db.pool:
        if not isolated():
            db.verify_role()
        while True:
            busy = False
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
                    logging.error("worker %s %s", shop, type(exc).__name__)
            if not busy:
                sleep(2)


if __name__ == "__main__":
    run()
