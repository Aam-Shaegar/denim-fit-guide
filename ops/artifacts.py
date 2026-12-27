import argparse
import hashlib
import json
from datetime import datetime
from pathlib import Path

from fit.factory import storage
from fit.repository.pg import Database
from fit.service.ports import Actor, BlobStore
from fit.settings import database_url, isolated, shop_list
from ml.dataset import dumps, snapshot


def upload(store: BlobStore, shop: str, path: Path) -> str:
    info = json.loads((path / "release.json").read_text())
    prefix = f"{shop}/registry/{info['version']}"
    files = ("fit.cbm", "risk.cbm", "metrics.json", "release.json")
    for name in files:
        data = (path / name).read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        if name.endswith(".cbm") and digest != info["hashes"][name[:-4]]:
            raise ValueError("weights changed")
        key = prefix + "/" + name
        store.put(key, data)
        if store.get(key) != data:
            raise ValueError("object mismatch")
    return prefix


def download(store: BlobStore, shop: str, path: Path, version: str, digest: str):
    prefix = f"{shop}/registry/{version}"
    manifest = store.get(prefix + "/release.json")
    if hashlib.sha256(manifest).hexdigest() != digest:
        raise ValueError("unapproved manifest")
    info = json.loads(manifest)
    if info["version"] != version:
        raise ValueError("version mismatch")
    objects = {"release.json": manifest, "metrics.json": store.get(prefix + "/metrics.json")}
    for name in ("fit", "risk"):
        data = store.get(prefix + "/" + name + ".cbm")
        if hashlib.sha256(data).hexdigest() != info["hashes"][name]:
            raise ValueError("corrupt weights")
        objects[name + ".cbm"] = data
    path.mkdir(parents=True, exist_ok=False, mode=0o700)
    for name, data in objects.items():
        (path / name).write_bytes(data)


def export_snapshot(db, store, shop, when):
    actor = Actor(shop, "batch", "dataset", "worker")
    with db.transaction(actor) as tx:
        tx.events.reconcile_daily()
        if not tx.events.current():
            raise ValueError("reconciliation pending")
    rows = snapshot(db.transaction, actor, when)
    if not rows:
        raise ValueError("empty eligible slice")
    data = dumps(rows)
    digest = hashlib.sha256(data).hexdigest()
    key = f"{shop}/slices/{digest}"
    store.put(key, data)
    if store.get(key) != data:
        raise ValueError("snapshot mismatch")
    return key


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("snapshot", "upload", "download"))
    parser.add_argument("shop")
    parser.add_argument("--path", type=Path)
    parser.add_argument("--as-of", type=datetime.fromisoformat)
    parser.add_argument("--version")
    parser.add_argument("--digest")
    args = parser.parse_args()
    shops, store = shop_list(), storage()
    if args.shop not in shops:
        parser.error("unknown shop")
    if args.action == "snapshot":
        if not args.as_of or not args.as_of.tzinfo:
            parser.error("supply --as-of with timezone")
        db = Database(database_url())
        with db.pool:
            if not isolated():
                db.verify_role()
            print(export_snapshot(db, store, args.shop, args.as_of))
    elif not args.path:
        parser.error("supply --path")
    elif args.action == "upload":
        print(upload(store, args.shop, args.path))
    else:
        if not args.version or not args.digest:
            parser.error("supply version and digest")
        download(store, args.shop, args.path, args.version, args.digest)


if __name__ == "__main__":
    main()
