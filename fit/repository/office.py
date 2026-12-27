from datetime import datetime

from fit.service.ports import Actor, Conflict, Forbidden


class PgOffice:
    def __init__(self, db, actor: Actor):
        self.db = db
        self.shop = actor.shop

    def accounts(self):
        return self.db.execute(
            """SELECT owner_id,role,changed_at,expires_at,
            CASE WHEN a.owner_id IS NULL THEN 'external'
                WHEN a.expires_at IS NULL THEN 'active'
                WHEN a.expires_at>now() THEN 'invited' ELSE 'expired' END AS state
            FROM staff s LEFT JOIN office_account a USING(shop,owner_id)
            WHERE shop=%s ORDER BY owner_id""",
            (self.shop,),
        ).fetchall()

    def invite(self, owner: str, role: str, digest: str, previous: datetime | None):
        args = (self.shop, owner)
        self.db.execute(
            "INSERT INTO staff(shop,owner_id,role) VALUES(%s,%s,%s) ON CONFLICT DO NOTHING",
            (*args, role),
        )
        staff = self.db.execute(
            "SELECT role FROM staff WHERE shop=%s AND owner_id=%s FOR UPDATE", args
        ).fetchone()
        current = self.db.execute(
            "SELECT changed_at FROM office_account WHERE shop=%s AND owner_id=%s", args
        ).fetchone()
        if (
            not staff
            or staff["role"] != role
            or (current["changed_at"] if current else None) != previous
        ):
            raise Conflict("account_changed")
        self.db.execute(
            """UPDATE staff SET last_step=-1, login_attempts=0, login_window=NULL
            WHERE shop=%s AND owner_id=%s""",
            args,
        )
        self.db.execute(
            "DELETE FROM access_session WHERE shop=%s AND owner_id=%s AND role!='shopper'", args
        )
        return self.db.execute(
            """INSERT INTO office_account(shop,owner_id,invitation_hash,expires_at)
            VALUES(%s,%s,%s,now()+interval '24 hours')
            ON CONFLICT(shop,owner_id) DO UPDATE SET password_hash=NULL,factor=NULL,
            invitation_hash=excluded.invitation_hash,expires_at=excluded.expires_at,
            changed_at=clock_timestamp() RETURNING expires_at""",
            (*args, digest),
        ).fetchone()["expires_at"]

    def invited(self, digest: str):
        row = self.db.execute(
            """SELECT a.owner_id FROM office_account a JOIN shop s USING(shop)
            WHERE a.shop=%s AND a.invitation_hash=%s AND a.expires_at>now() AND NOT s.suspended""",
            (self.shop, digest),
        ).fetchone()
        if not row:
            raise Forbidden("invitation")
        return row["owner_id"]

    def activate(self, owner: str, digest: str, password_hash: str, factor: bytes):
        updated = self.db.execute(
            """UPDATE office_account SET password_hash=%s,factor=%s,invitation_hash=NULL,
            expires_at=NULL,changed_at=clock_timestamp()
            WHERE shop=%s AND owner_id=%s AND invitation_hash=%s AND expires_at>clock_timestamp()""",
            (password_hash, factor, self.shop, owner, digest),
        )
        if updated.rowcount != 1:
            raise Forbidden("invitation")

    def account(self, owner: str):
        return self.db.execute(
            """SELECT a.password_hash,a.factor FROM office_account a JOIN shop s USING(shop)
            WHERE a.shop=%s AND a.owner_id=%s AND a.password_hash IS NOT NULL AND NOT s.suspended""",
            (self.shop, owner),
        ).fetchone()

    def confirm(self, owner: str, password_hash: str):
        if not self.db.execute(
            """SELECT 1 FROM office_account WHERE shop=%s AND owner_id=%s AND password_hash=%s
            FOR SHARE""",
            (self.shop, owner, password_hash),
        ).fetchone():
            raise Forbidden("credentials")

    def remaining(self, session: str):
        row = self.db.execute(
            """SELECT floor(extract(epoch FROM expires_at-clock_timestamp()))::int AS seconds
            FROM access_session WHERE shop=%s AND session_id=%s""",
            (self.shop, session),
        ).fetchone()
        if not row or row["seconds"] < 1:
            raise Forbidden("session")
        return row["seconds"]
