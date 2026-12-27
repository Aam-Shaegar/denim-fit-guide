from dataclasses import asdict
from datetime import datetime
from typing import Protocol

from fit.domain.fit import SizeError
from fit.service.cases import ImportCatalog, fingerprint
from fit.service.ports import Actor, Conflict, Unit
from fit.service.sheet import Submission, read_sheet, suggest, transform


class InventoryRepository(Protocol):
    def mapping(self) -> dict | None: ...
    def remember(self, mapping: dict) -> None: ...
    def state(self, lock: bool = False) -> dict: ...
    def busy(self) -> bool: ...
    def versions(self) -> list[dict]: ...
    def recent(self) -> list[dict]: ...
    def rows(self, version: str | None, search: str, page: int) -> tuple[int, list[dict]]: ...
    def match(self, digest: str) -> str | None: ...
    def skus(self, version: str | None) -> set[str]: ...
    def stocks(self, skus: list[str]) -> dict[str, datetime]: ...
    def stage(
        self, job_id: str, version: str | None, quantities: dict, stamp: datetime
    ) -> None: ...
    def activate(self, version: str) -> None: ...
    def apply(self, quantities: dict[str, int], stamp: datetime) -> int: ...


def editable(tx: Unit):
    state = tx.inventory.state(lock=True)
    if tx.analysis.frozen():
        raise Conflict("experiment")
    if tx.inventory.busy():
        raise Conflict("import_running")
    return state


def review(tx: Unit, upload: Submission, version: str | None):
    match = tx.inventory.match(upload.digest)
    previous = tx.inventory.skus(version)
    current = {v.sku for v in upload.variants}
    stock = tx.inventory.stocks(sorted(upload.quantities))
    receipt = fingerprint(
        {
            "version": version,
            "digest": upload.digest,
            "quantities": upload.quantities,
            "stock": stock,
            "match": match,
        }
    )
    return {
        "base_version": version,
        "existing_version": match,
        "added": len(current - previous),
        "retained": len(current & previous),
        "removed": len(previous - current),
        "removed_sample": sorted(previous - current)[:20],
        "stock_updates": len(upload.quantities),
        "receipt": receipt,
    }


class Inventory:
    def __init__(self, imports: ImportCatalog):
        self.transactions = imports.transactions
        self.store = imports.store

    def browse(self, actor: Actor, search: str, page: int):
        actor.allow("admin", "technologist")
        with self.transactions(actor, consistent=True) as tx:
            version = tx.inventory.state()["active_version"]
            total, items = tx.inventory.rows(version, search, page)
            return {
                "version": version,
                "total": total,
                "items": items,
                "versions": tx.inventory.versions(),
                "jobs": tx.inventory.recent(),
                "busy": tx.inventory.busy(),
                "experiment": tx.analysis.frozen(),
            }

    def inspect(self, actor: Actor, content: bytes):
        actor.allow("admin", "technologist")
        sheet = read_sheet(content)
        with self.transactions(actor) as tx:
            suggested, reused = suggest(sheet, tx.inventory.mapping())
        return {
            "headers": sheet.headers,
            "examples": [[v[:100] for v in row] for row in sheet.rows[:3]],
            "count": len(sheet.rows),
            "encoding": sheet.encoding,
            "delimiter": sheet.delimiter,
            "mapping": suggested,
            "reused": reused,
        }

    def preview(self, actor: Actor, content: bytes, mapping: dict):
        actor.allow("admin", "technologist")
        upload = transform(actor.shop, read_sheet(content), mapping)
        changes = None
        if not upload.problems:
            with self.transactions(actor, consistent=True) as tx:
                changes = review(tx, upload, tx.inventory.state()["active_version"])
        return {
            "count": upload.count,
            "errors": len(upload.problems),
            "issues": [asdict(problem) for problem in upload.problems[:100]],
            "changes": changes,
            "sample": [
                {
                    "sku": v.sku,
                    "style_id": v.key.style_id,
                    "size": v.key.size,
                    "brand": v.brand,
                    "waist_mm": v.garment.waist.mm,
                    "inseam_mm": v.garment.inseam.mm,
                    "quantity": upload.quantities.get(v.sku),
                }
                for v in upload.variants[:5]
            ],
        }

    def submit(self, actor: Actor, content: bytes, mapping: dict, receipt: str, replace: bool):
        actor.allow("admin", "technologist")
        sheet = read_sheet(content)
        upload = transform(actor.shop, sheet, mapping)
        if upload.problems:
            raise SizeError("invalid_rows")
        with self.transactions(actor, consistent=True) as tx:
            state = tx.inventory.state()
            changes = review(tx, upload, state["active_version"])
            if receipt != changes["receipt"]:
                raise Conflict("preview_changed")
            if changes["removed"] and not replace:
                raise Conflict("confirm_removal")
        existing = changes["existing_version"]
        key = f"{actor.shop}/incoming/{upload.digest}"
        if not existing:
            self.store.put(key, upload.content)
        with self.transactions(actor) as tx:
            state = editable(tx)
            version = state["active_version"]
            if review(tx, upload, version)["receipt"] != receipt:
                raise Conflict("preview_changed")
            tx.inventory.remember({"headers": sheet.headers, "mapping": mapping})
            if existing:
                if existing != version:
                    tx.inventory.activate(existing)
                count = tx.inventory.apply(upload.quantities, state["stamp"])
                if count != len(upload.quantities):
                    raise Conflict("stock_changed")
                tx.operations.audit("catalog_reuse", existing + "/" + str(count))
                return {"version": existing, "job_id": None}
            job = tx.catalog.enqueue(upload.digest, key)
            tx.inventory.stage(job, version, upload.quantities, state["stamp"])
            tx.operations.audit("catalog_submit", job)
            return {"version": None, "job_id": job}

    def restore(self, actor: Actor, base: str, version: str):
        actor.allow("admin")
        with self.transactions(actor) as tx:
            if editable(tx)["active_version"] != base or base == version:
                raise Conflict("catalog_changed")
            tx.inventory.activate(version)
            tx.operations.audit("catalog_restore", base + "/" + version)

    def stock(self, actor: Actor, version: str, updates: list[dict]):
        actor.allow("admin", "technologist")
        quantities = {x["sku"]: x["quantity"] for x in updates}
        if len(quantities) != len(updates):
            raise SizeError("duplicate")
        with self.transactions(actor) as tx:
            state = tx.inventory.state(lock=True)
            if state["active_version"] != version or set(quantities) - tx.inventory.skus(version):
                raise Conflict("catalog_changed")
            observed = tx.inventory.stocks(list(quantities))
            if any(x["previous"] != observed.get(x["sku"]) for x in updates) or tx.inventory.apply(
                quantities, state["stamp"]
            ) != len(quantities):
                raise Conflict("stock_changed")
            tx.operations.audit("catalog_stock", version + "/" + str(len(updates)))
