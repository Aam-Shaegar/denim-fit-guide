import argparse
import hashlib
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from fit.factory import storage
from fit.repository.pg import Database
from fit.settings import database_url, isolated, shop_list, shop_name
from ml.dataset import read
from ml.train import train
from ops.artifacts import eligible, save_snapshot


def growth(rows, since: datetime):
    recent = [r for r in rows if r.mature > since]
    return {
        "mature_lines": len(rows),
        "new_chains": len({x.chain for x in recent if x.ratings or x.delivered > x.unknown}),
        "new_ratings": sum(len(r.ratings.keys() & r.features.delta.keys()) for r in recent),
        "new_return_labels": sum(r.delivered - r.unknown for r in recent),
        "unknown": sum(r.unknown for r in recent),
    }


def prepare(db, store, shop, since, as_of, minimum):
    if not since.tzinfo or not as_of.tzinfo or since >= as_of or minimum < 1:
        raise ValueError("period or threshold")
    rows = eligible(db, shop, as_of)
    result = growth(rows, since) | {
        "state": "waiting",
        "since": since.isoformat(),
        "as_of": as_of.isoformat(),
    }
    if result["new_chains"] >= minimum:
        key = save_snapshot(store, shop, rows)
        result.update(state="ready", digest=key.split("/")[-1])
    return result


def candidate(store, shop: str, digest: str, cuts: tuple, holdout: set[str], out: Path):
    if not re.fullmatch(r"[a-f0-9]{64}", digest):
        raise ValueError("slice digest")
    if (
        len(cuts) != 3
        or not all(c.tzinfo for c in cuts)
        or cuts[-1] > datetime.now(UTC)
        or not holdout
    ):
        raise ValueError("holdout and known cuts required")
    data = store.get(f"{shop_name(shop)}/slices/{digest}")
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("snapshot changed")
    with TemporaryDirectory() as directory:
        path = Path(directory) / "source.jsonl"
        path.write_bytes(data)
        rows = read(path)
    source = "synthetic" if any(r.synthetic_source for r in rows) else "partner"
    return train(rows, cuts, holdout, out, source)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("shop")
    sub = parser.add_subparsers(dest="action", required=True)
    check = sub.add_parser("prepare")
    check.add_argument("--since", type=datetime.fromisoformat, required=True)
    check.add_argument("--as-of", type=datetime.fromisoformat, required=True)
    check.add_argument("--minimum", type=int, required=True)
    fit = sub.add_parser("fit")
    fit.add_argument("--digest", required=True)
    fit.add_argument("--cuts", type=datetime.fromisoformat, nargs=3, required=True)
    fit.add_argument("--holdout", nargs="+", required=True)
    fit.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.shop not in shop_list():
        parser.error("unknown shop")
    store = storage()
    if args.action == "prepare":
        db = Database(database_url())
        with db.pool:
            if not isolated():
                db.verify_role()
            result = prepare(db, store, args.shop, args.since, args.as_of, args.minimum)
    else:
        result = candidate(
            store, args.shop, args.digest, tuple(args.cuts), set(args.holdout), args.out
        )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
