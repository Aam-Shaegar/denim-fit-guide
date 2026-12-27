from fit.service.ports import Actor, Forbidden


class PgEmbed:
    def __init__(self, db, actor: Actor):
        self.db = db
        self.shop = actor.shop
        self.session = actor.session

    def allowed(self, origin: str):
        return bool(
            self.db.execute(
                "SELECT 1 FROM storefront WHERE shop=%s AND origin=%s", (self.shop, origin)
            ).fetchone()
        )

    def live(self):
        row = self.db.execute(
            """SELECT w.live,w.published_at,s.active_version,s.guest_generation
            FROM shop s JOIN showcase w USING(shop) WHERE s.shop=%s AND s.enabled
            AND NOT s.suspended AND w.visible AND s.active_version IS NOT NULL
            FOR SHARE OF s,w""",
            (self.shop,),
        ).fetchone()
        if not row:
            raise Forbidden("inactive")
        return row

    def bind(self, session: str, style: str, settings: dict):
        self.db.execute(
            """INSERT INTO embed_context(shop,session_id,style_id,version,published_at,generation)
            VALUES (%s,%s,%s,%s,%s,%s)""",
            (
                self.shop,
                session,
                style,
                settings["active_version"],
                settings["published_at"],
                settings["guest_generation"],
            ),
        )

    def scope(self):
        row = self.db.execute(
            """SELECT e.style_id FROM embed_context e JOIN shop s USING(shop)
            JOIN showcase w USING(shop) WHERE e.shop=%s AND e.session_id=%s AND s.enabled
            AND NOT s.suspended AND w.visible AND s.active_version=e.version
            AND w.published_at=e.published_at AND e.generation=s.guest_generation FOR SHARE OF s,w""",
            (self.shop, self.session),
        ).fetchone()
        if not row:
            raise Forbidden("inactive")
        return row["style_id"]
