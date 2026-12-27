from psycopg.errors import ForeignKeyViolation

from fit.service.access import RateLimit
from fit.service.ports import Actor, Forbidden


class PgSessions:
    def __init__(self, db, actor: Actor):
        self.db = db
        self.shop = actor.shop

    def create(self, session: Actor, origin: str, digest: str):
        try:
            result = self.db.execute(
                """INSERT INTO access_session(shop,session_id,origin,owner_id,role,token_hash)
                SELECT s.shop,%s,f.origin,%s,%s,%s FROM storefront f JOIN shop s USING(shop)
                WHERE s.shop=%s AND f.origin=%s AND NOT s.suspended FOR SHARE OF s""",
                (session.session, session.owner, session.role, digest, self.shop, origin),
            )
        except ForeignKeyViolation as exc:
            raise Forbidden("storefront") from exc
        if not result.rowcount:
            raise Forbidden("storefront")

    def find(self, digest: str, origin: str | None, limit: int) -> Actor:
        row = self.db.execute(
            """UPDATE access_session SET minute=date_trunc('minute',now()),
            hits=CASE WHEN minute=date_trunc('minute',now()) THEN hits+1 ELSE 1 END
            WHERE shop=%s AND token_hash=%s AND expires_at>now() AND origin=coalesce(%s,origin)
            RETURNING session_id,owner_id,role,hits""",
            (self.shop, digest, origin),
        ).fetchone()
        if not row:
            raise Forbidden("session")
        if row["hits"] > limit:
            raise RateLimit("rate")
        return Actor(self.shop, row["session_id"], row["owner_id"], row["role"], True)

    def revoke(self, session: str):
        self.db.execute(
            "DELETE FROM access_session WHERE shop=%s AND session_id=%s", (self.shop, session)
        )

    def sweep(self):
        self.db.execute(
            "DELETE FROM access_session WHERE shop=%s AND expires_at<=now()", (self.shop,)
        )
        self.db.execute(
            """DELETE FROM replay r WHERE shop=%s AND (expires_at<=now() OR NOT EXISTS
            (SELECT 1 FROM access_session s WHERE s.shop=r.shop AND s.session_id=r.session_id))""",
            (self.shop,),
        )

    def attempt(self, owner: str) -> bool:
        return bool(
            self.db.execute(
                """UPDATE staff SET
             login_attempts=CASE WHEN login_window>now()-interval '5 minutes' THEN login_attempts+1 ELSE 1 END,
             login_window=CASE WHEN login_window>now()-interval '5 minutes' THEN login_window ELSE now() END
             WHERE shop=%s AND owner_id=%s AND (login_attempts<5 OR login_window<=now()-interval '5 minutes')""",
                (self.shop, owner),
            ).rowcount
        )

    def staff(self, owner: str, step: int) -> str:
        row = self.db.execute(
            """UPDATE staff SET last_step=%s,login_attempts=0 WHERE shop=%s AND owner_id=%s AND last_step<%s
            RETURNING role""",
            (step, self.shop, owner, step),
        ).fetchone()
        if not row:
            raise Forbidden("staff")
        return row["role"]

    def integration(self) -> bool:
        row = self.db.execute(
            "SELECT integration_enabled FROM shop WHERE shop=%s AND NOT suspended FOR SHARE",
            (self.shop,),
        ).fetchone()
        return bool(row and row["integration_enabled"])
