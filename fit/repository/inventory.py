from datetime import datetime

from psycopg.types.json import Jsonb

from fit.service.ports import Actor, Conflict, Missing


def record_stock(db, shop: str, quantities: dict[str, int], stamp: datetime):
    return db.execute(
        """INSERT INTO stock(shop,sku,quantity,observed_at)
        SELECT %s,k,q::int,%s FROM jsonb_each_text(%s) AS updates(k,q) ORDER BY k
        ON CONFLICT(shop,sku) DO UPDATE SET quantity=excluded.quantity,observed_at=excluded.observed_at
        WHERE stock.observed_at<excluded.observed_at""",
        (shop, stamp, Jsonb(quantities)),
    ).rowcount


class PgInventory:
    def __init__(self, db, actor: Actor):
        self.db = db
        self.shop = actor.shop

    def mapping(self):
        row = self.db.execute(
            "SELECT mapping FROM catalog_mapping WHERE shop=%s", (self.shop,)
        ).fetchone()
        return row["mapping"] if row else None

    def remember(self, mapping: dict):
        self.db.execute(
            """INSERT INTO catalog_mapping VALUES (%s,%s) ON CONFLICT(shop)
            DO UPDATE SET mapping=excluded.mapping""",
            (self.shop, Jsonb(mapping)),
        )

    def state(self, lock=False):
        row = self.db.execute(
            """SELECT active_version,clock_timestamp() AS stamp
            FROM shop WHERE shop=%s AND NOT suspended"""
            + (" FOR UPDATE" if lock else ""),
            (self.shop,),
        ).fetchone()
        if not row:
            raise Missing("shop")
        return row

    def busy(self):
        return bool(
            self.db.execute(
                "SELECT 1 FROM job WHERE shop=%s AND kind='import' AND state IN ('running','pending')",
                (self.shop,),
            ).fetchone()
        )

    def versions(self):
        return self.db.execute(
            """SELECT c.version,c.created_at,
            (SELECT count(*) FROM variant v WHERE v.shop=c.shop AND v.version=c.version) AS variants
            FROM catalog c WHERE c.shop=%s ORDER BY c.created_at DESC LIMIT 20""",
            (self.shop,),
        ).fetchall()

    def recent(self):
        return self.db.execute(
            """SELECT id::text AS job_id,state,created_at,result,attempts,stock_applied,stock_kept
            FROM job WHERE shop=%s AND kind='import' ORDER BY uploaded_at DESC,id DESC LIMIT 10""",
            (self.shop,),
        ).fetchall()

    def rows(self, version: str | None, search: str, page: int):
        args = (self.shop, version, search.lower())
        where = """ WHERE v.shop=%s AND v.version=%s AND
            strpos(lower(concat_ws(' ',v.sku,v.style_id,v.brand,v.batch,v.size,v.color)),%s)>0"""
        total = self.db.execute("SELECT count(*) AS n FROM variant v" + where, args).fetchone()["n"]
        results = self.db.execute(
            """SELECT v.sku,v.style_id,v.brand,v.batch,v.size,v.color,
            w.mm AS waist_mm,i.mm AS inseam_mm,s.quantity,s.observed_at,
            CASE WHEN q.batch IS NOT NULL THEN 'quarantine'
            WHEN NOT (v.valid_from<=CURRENT_DATE AND CURRENT_DATE<v.valid_until) THEN 'inactive'
            WHEN EXISTS (SELECT 1 FROM measurement m WHERE m.shop=v.shop AND m.version=v.version
            AND m.sku=v.sku AND m.method!='flat_v1') THEN 'method'
            ELSE 'active' END AS state
            FROM variant v LEFT JOIN stock s ON v.shop=s.shop AND v.sku=s.sku
            LEFT JOIN quarantine q ON v.shop=q.shop AND v.batch=q.batch
            JOIN measurement w ON v.shop=w.shop AND v.version=w.version AND v.sku=w.sku AND w.zone='waist'
            JOIN measurement i ON v.shop=i.shop AND v.version=i.version AND v.sku=i.sku AND i.zone='inseam'"""
            + where
            + " ORDER BY v.style_id,v.sku LIMIT 25 OFFSET %s",
            (*args, (page - 1) * 25),
        ).fetchall()
        return total, results

    def match(self, digest: str):
        row = self.db.execute(
            "SELECT version FROM catalog WHERE shop=%s AND digest=%s", (self.shop, digest)
        ).fetchone()
        return row["version"] if row else None

    def skus(self, version: str | None):
        return {
            r["sku"]
            for r in self.db.execute(
                "SELECT sku FROM variant WHERE shop=%s AND version=%s", (self.shop, version)
            )
        }

    def stocks(self, skus: list[str]):
        if not skus:
            return {}
        return {
            r["sku"]: r["observed_at"]
            for r in self.db.execute(
                "SELECT sku,observed_at FROM stock WHERE shop=%s AND sku=ANY(%s)", (self.shop, skus)
            )
        }

    def stage(self, job_id: str, version: str | None, quantities: dict, stamp: datetime):
        if not self.db.execute(
            """UPDATE job SET replacement=%s,stock_time=%s,state='pending',
            attempts=0,ready_at=now(),result=NULL WHERE shop=%s AND id=%s
            AND (state='pending' OR (state='done' AND result='obsolete'))""",
            (Jsonb({"base": version, "stock": quantities}), stamp, self.shop, job_id),
        ).rowcount:
            raise Conflict("job_state")

    def activate(self, version: str):
        if not self.db.execute(
            """UPDATE shop SET active_version=%s WHERE shop=%s
            AND EXISTS (SELECT 1 FROM catalog WHERE shop=%s AND version=%s)""",
            (version, self.shop, self.shop, version),
        ).rowcount:
            raise Missing("catalog_version")

    def apply(self, quantities: dict[str, int], stamp: datetime):
        return record_stock(self.db, self.shop, quantities, stamp)
