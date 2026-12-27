import argparse
import json
from datetime import date
from pathlib import Path

from fit.repository.pg import Database
from fit.service.monitoring import month
from fit.service.ports import Actor
from fit.settings import database_url, shop_list


def quote(visits: int, bands: list[list[int]]) -> int:
    if type(visits) is not int or visits < 0 or not bands:
        raise ValueError("monthly volume or bands")
    last = -1
    price = None
    for limit, fee in bands:
        if type(limit) is not int or type(fee) is not int or limit <= last or fee < 0:
            raise ValueError("invalid price band")
        if price is None and visits <= limit:
            price = fee
        last = limit
    if price is None:
        raise ValueError("volume outside contract")
    return price


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("shop")
    parser.add_argument("--month", required=True, type=date.fromisoformat)
    parser.add_argument("--terms", required=True, type=Path)
    args = parser.parse_args()
    db, shops = Database(database_url()), shop_list()
    if args.shop not in shops or args.month.year >= 9999:
        parser.error("check account and month")
    start, end = month(args.month)
    terms = json.loads(args.terms.read_text())
    actor = Actor(args.shop, "report", "finance", "worker")
    with db.pool, db.transaction(actor) as tx:
        usage = tx.monitoring.usage(start, end)
    price = quote(usage["visits"], terms[args.shop][start.isoformat()])
    print(json.dumps({"month": start.isoformat(), "estimated_kopecks": price, "usage": usage}))


if __name__ == "__main__":
    main()
