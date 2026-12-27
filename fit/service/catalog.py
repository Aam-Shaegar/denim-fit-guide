import csv
import hashlib
import io
import re
from collections import Counter, defaultdict
from datetime import date

from fit.domain.fit import (
    Garment,
    Measurement,
    Method,
    SizeError,
    Variant,
    VariantKey,
    Zone,
    millimetres,
)
from fit.service.ports import Actor, BlobStore, Problem, Transactions

FIELDS = "sku;style_id;color;batch;size;brand;scale;region;cut;stretch;waist;inseam;hip;rise;unit;method;source;tolerance_mm;valid_from;valid_until"


def parse_row(shop: str, r: dict[str, str]) -> Variant:
    if (
        None in r
        or None in r.values()
        or any(len(x) > 100 or not x.isprintable() or x != x.strip() for x in r.values())
    ):
        raise SizeError("columns")
    for name in ("sku", "style_id"):
        if r[name] in (".", "..") or not re.fullmatch(r"[a-zA-Z0-9_.-]{1,80}", r[name]):
            raise SizeError(name)
    key = VariantKey(shop, r["style_id"], r["color"], r["batch"], r["size"])
    zones = {}
    for z in Zone:
        if not r[z] and z in (Zone.RISE, Zone.HIP):
            continue
        if not re.fullmatch(r"[0-9]+(?:[.,][0-9]+)?", r[z]):
            raise SizeError("length")
        zones[z] = Measurement(
            z,
            millimetres(r[z].replace(",", "."), r["unit"]),
            int(r["tolerance_mm"]),
            Method(r["method"]),
            r["source"],
        )
    garment = Garment(**zones, cut=r["cut"], stretch=int(r["stretch"]) if r["stretch"] else None)
    return Variant(
        key,
        r["sku"],
        r["brand"],
        garment,
        r["scale"],
        r["region"],
        date.fromisoformat(r["valid_from"]),
        date.fromisoformat(r["valid_until"]),
    )


def parse(shop: str, content: bytes) -> tuple[list[Variant], list[Problem]]:
    errors = []
    rows = []
    try:
        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = content.decode("cp1251")
        reader = csv.DictReader(io.StringIO(text, newline=""), delimiter=";", strict=True)
        if reader.fieldnames != FIELDS.split(";"):
            return [], [Problem(1, "", "header")]
        for n, r in enumerate(reader, 2):
            try:
                rows.append((n, parse_row(shop, r)))
            except ValueError as e:
                reason = str(e) if isinstance(e, SizeError) else "invalid_value"
                batch = r.get("batch") or ""
                errors.append(
                    Problem(
                        n,
                        batch
                        if batch.isprintable() and len(batch) <= 100 and batch == batch.strip()
                        else "",
                        reason,
                    )
                )
    except csv.Error, UnicodeError:
        return [], [Problem(1, "", "file")]
    keys = Counter(v.key for _, v in rows)
    skus = Counter(v.sku for _, v in rows)
    identities = defaultdict(set)
    for _, v in rows:
        identities[v.key.style_id].add((v.brand, v.key.color))
    good = []
    for n, v in rows:
        if keys[v.key] > 1 or skus[v.sku] > 1:
            errors.append(Problem(n, v.key.batch, "duplicate"))
        elif len(identities[v.key.style_id]) != 1:
            errors.append(Problem(n, v.key.batch, "ambiguous_style"))
        else:
            good.append(v)
    return good, errors or ([] if good else [Problem(1, "", "empty")])


class CatalogWorker:
    def __init__(self, transactions: Transactions, store: BlobStore):
        self.transactions = transactions
        self.store = store

    def run(self, actor: Actor) -> bool:
        actor.allow("worker")
        with self.transactions(actor) as tx:
            job = tx.catalog.lease()
        if not job:
            return False
        try:
            data = self.store.get(job.object_key)
            if hashlib.sha256(data).hexdigest() != job.digest:
                raise ValueError("corrupt_upload")
            items, errors = parse(actor.shop, data)
            with self.transactions(actor) as tx:
                tx.catalog.publish(job, items, errors)
        except Exception:
            with self.transactions(actor) as tx:
                tx.catalog.retry(job)
            raise
        return True
