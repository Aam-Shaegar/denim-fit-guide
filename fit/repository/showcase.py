from psycopg.types.json import Jsonb

from fit.service.ports import Actor, Conflict, Forbidden


class PgShowcase:
    def __init__(self, db, actor: Actor):
        self.db = db
        self.shop = actor.shop

    def state(self, lock=False):
        row = self.db.execute(
            """SELECT s.revision AS settings_revision,s.enabled,s.integration_enabled,
            s.active_version AS catalog_version,coalesce(w.revision,0) AS revision,
            w.draft,w.live,w.previous,w.published_at,coalesce(w.visible,false) AS visible,
            w.tested_version,w.tested_style,w.tested_skus
            FROM shop s LEFT JOIN showcase w USING(shop) WHERE s.shop=%s AND NOT s.suspended"""
            + (" FOR UPDATE OF s" if lock else ""),
            (self.shop,),
        ).fetchone()
        if not row:
            raise Forbidden("shop")
        return row

    def origins(self):
        return [
            row["origin"]
            for row in self.db.execute(
                "SELECT origin FROM storefront WHERE shop=%s ORDER BY origin", (self.shop,)
            )
        ]

    def connections(self, style: str):
        rows = self.db.execute(
            """SELECT a.origin,bool_or(EXISTS (
                SELECT 1 FROM replay r WHERE r.shop=a.shop AND r.session_id=a.session_id
                AND r.state='done' AND r.expires_at>now()
            )) AS compared FROM access_session a JOIN embed_context e USING(shop,session_id)
            JOIN shop s USING(shop) JOIN showcase w USING(shop)
            WHERE a.shop=%s AND a.role='guest' AND a.expires_at>now()
            AND e.style_id=%s AND e.version=s.active_version
            AND e.published_at=w.published_at AND e.generation=s.guest_generation
            GROUP BY a.origin""",
            (self.shop, style),
        )
        return {row["origin"]: "compared" if row["compared"] else "opened" for row in rows}

    def inventory(self):
        return self.db.execute(
            """WITH usable AS (
            SELECT v.style_id,v.sku,coalesce(k.quantity,0)>0 AS available
            FROM shop s JOIN variant v ON v.shop=s.shop AND v.version=s.active_version
            LEFT JOIN stock k ON k.shop=v.shop AND k.sku=v.sku
            WHERE v.shop=%s AND v.valid_from<=CURRENT_DATE AND CURRENT_DATE<v.valid_until
            AND NOT EXISTS (SELECT 1 FROM quarantine q WHERE q.shop=v.shop AND q.batch=v.batch)
            AND NOT EXISTS (SELECT 1 FROM measurement m WHERE m.shop=v.shop AND m.version=v.version
                AND m.sku=v.sku AND m.method!='flat_v1'))
            SELECT count(*) AS variants,count(DISTINCT style_id) AS styles,
            count(*) FILTER (WHERE available) AS in_stock,
            coalesce(min(style_id) FILTER (WHERE available),min(style_id)) AS example
            FROM usable""",
            (self.shop,),
        ).fetchone()

    def save(self, revision: int, draft: dict):
        if not self.db.execute(
            """INSERT INTO showcase (shop,revision,draft) VALUES (%s,1,%s)
            ON CONFLICT(shop) DO UPDATE SET revision=showcase.revision+1,draft=excluded.draft,
            tested_style=NULL,tested_version=NULL,tested_skus='{}'
            WHERE showcase.revision=%s""",
            (self.shop, Jsonb(draft), revision),
        ).rowcount:
            raise Conflict("revision")

    def tested(self, revision: int, version: str, style: str, skus: list[str]):
        if not self.db.execute(
            """UPDATE showcase SET tested_style=%s,tested_version=%s,tested_skus=%s
            WHERE shop=%s AND revision=%s""",
            (style, version, skus, self.shop, revision),
        ).rowcount:
            raise Conflict("revision")

    def publish(self, revision: int, live: dict):
        if not self.db.execute(
            """UPDATE showcase SET revision=revision+1,visible=true,published_at=now(),
            previous=CASE WHEN live IS DISTINCT FROM %s THEN live ELSE previous END,live=%s
            WHERE shop=%s AND revision=%s""",
            (Jsonb(live), Jsonb(live), self.shop, revision),
        ).rowcount:
            raise Conflict("revision")

    def visibility(self, revision: int, active: bool):
        if not self.db.execute(
            "UPDATE showcase SET revision=revision+1,visible=%s WHERE shop=%s AND revision=%s",
            (active, self.shop, revision),
        ).rowcount:
            raise Conflict("revision")

        if not active:
            self.db.execute(
                "UPDATE shop SET guest_generation=guest_generation+1 WHERE shop=%s", (self.shop,)
            )

    def enable(self):
        self.db.execute(
            "UPDATE shop SET revision=revision+1,enabled=true WHERE shop=%s AND NOT enabled",
            (self.shop,),
        )
