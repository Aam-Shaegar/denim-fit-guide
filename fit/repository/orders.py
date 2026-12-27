from dataclasses import asdict
from datetime import datetime

from psycopg.types.json import Jsonb

from fit.domain.outcomes import OrderEvent
from fit.service.ports import Actor, Conflict, Missing


class PgEvents:
    def __init__(self, db, actor: Actor):
        self.db = db
        self.shop = actor.shop

    def _link_visit(self, line_id: str):
        chain = self.db.execute(
            """WITH RECURSIVE linked AS (
              SELECT line_id,exchange_parent_id,visit_id FROM order_line WHERE shop=%s AND line_id=%s
              UNION
              SELECT l.line_id,l.exchange_parent_id,l.visit_id FROM linked p JOIN order_line l
              ON l.shop=%s AND (l.line_id=p.exchange_parent_id OR l.exchange_parent_id=p.line_id))
            SELECT line_id,visit_id FROM linked""",
            (self.shop, line_id, self.shop),
        ).fetchall()
        visits = {row["visit_id"] for row in chain if row["visit_id"]}
        missing = [row["line_id"] for row in chain if not row["visit_id"]]
        if len(visits) > 1:
            raise Conflict("exchange_visit")
        if visits and missing:
            self.db.execute(
                "UPDATE order_line SET visit_id=%s WHERE shop=%s AND line_id=ANY(%s) AND visit_id IS NULL",
                (visits.pop(), self.shop, missing),
            )

    def record(self, event: OrderEvent) -> bool:
        raw = asdict(event)
        raw.pop("received_at")
        raw["occurred_at"] = event.occurred_at.isoformat()
        args = (self.shop, event.line_id)
        self.db.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", ("event:" + self.shop,))
        old = self.db.execute(
            "SELECT payload FROM order_event WHERE shop=%s AND event_id=%s",
            (self.shop, event.event_id),
        ).fetchone()
        if old:
            previous = {
                "new_customer": None,
                "new_collection": None,
                "voluntary_pair": False,
            } | old["payload"]
            if previous != raw:
                raise Conflict("event_payload")
            return False
        if (
            event.decision_id
            and not self.db.execute(
                "SELECT 1 FROM decision WHERE shop=%s AND decision_id=%s",
                (self.shop, event.decision_id),
            ).fetchone()
        ):
            raise Missing("decision")
        if (
            event.visit_id
            and not self.db.execute(
                "SELECT 1 FROM assignment WHERE shop=%s AND visit_id=%s",
                (self.shop, event.visit_id),
            ).fetchone()
        ):
            raise Missing("assignment")
        if event.exchange_parent_id:
            line = self.db.execute(
                """WITH RECURSIVE parents AS (
                SELECT line_id,exchange_parent_id FROM order_line WHERE shop=%s AND line_id=%s
                UNION SELECT l.line_id,l.exchange_parent_id FROM order_line l JOIN parents p ON l.line_id=p.exchange_parent_id
                WHERE l.shop=%s) SELECT line_id FROM parents""",
                (self.shop, event.exchange_parent_id, self.shop),
            ).fetchall()
            if not line:
                raise Missing("parent")
            if any(r["line_id"] == event.line_id for r in line):
                raise Conflict("exchange_cycle")
        if (
            event.corrects
            and not self.db.execute(
                """SELECT 1 FROM order_event WHERE shop=%s AND line_id=%s
               AND event_id=%s AND kind IN ('return','exchange')""",
                (*args, event.corrects),
            ).fetchone()
        ):
            raise Missing("corrected_event")
        linked = self.db.execute(
            """INSERT INTO order_line(shop,line_id,sku,decision_id,exchange_parent_id,visit_id,catalog_version)
         SELECT %s,%s,%s,%s,%s,%s,active_version FROM shop WHERE shop=%s ON CONFLICT(shop,line_id) DO UPDATE SET
         decision_id=coalesce(order_line.decision_id,excluded.decision_id),
         exchange_parent_id=coalesce(order_line.exchange_parent_id,excluded.exchange_parent_id),
         visit_id=coalesce(order_line.visit_id,excluded.visit_id)
         WHERE order_line.sku=excluded.sku AND
         (order_line.decision_id IS NULL OR excluded.decision_id IS NULL OR order_line.decision_id=excluded.decision_id) AND
         (order_line.exchange_parent_id IS NULL OR excluded.exchange_parent_id IS NULL OR order_line.exchange_parent_id=excluded.exchange_parent_id) AND
         (order_line.visit_id IS NULL OR excluded.visit_id IS NULL OR order_line.visit_id=excluded.visit_id)""",
            (
                *args,
                event.sku,
                event.decision_id,
                event.exchange_parent_id,
                event.visit_id,
                self.shop,
            ),
        )
        if not linked.rowcount:
            raise Conflict("line_changed")
        if event.exchange_parent_id or event.visit_id:
            self._link_visit(event.line_id)
        self.db.execute(
            """INSERT INTO order_event(shop,event_id,line_id,kind,occurred_at,schema_version,quantity,payload)
         VALUES(%s,%s,%s,%s,%s,%s,%s,%s)""",
            (
                self.shop,
                event.event_id,
                event.line_id,
                event.kind,
                event.occurred_at,
                event.schema_version,
                event.quantity,
                Jsonb(raw),
            ),
        )
        if event.kind == "delivery":
            self.db.execute(
                """UPDATE reconciliation SET delivered=delivered+%s,checked_at=now()
                WHERE shop=%s AND day=%s::timestamptz::date""",
                (event.quantity, self.shop, event.occurred_at),
            )
        return True

    def until(self, as_of: datetime) -> list[OrderEvent]:
        rows = self.db.execute(
            """SELECT payload,occurred_at,received_at FROM order_event
           WHERE shop=%s AND occurred_at<=%s AND received_at<=%s ORDER BY received_at,event_id""",
            (self.shop, as_of, as_of),
        )
        return [
            OrderEvent(
                **(
                    r["payload"]
                    | {"occurred_at": r["occurred_at"], "received_at": r["received_at"]}
                )
            )
            for r in rows
        ]

    def reconcile(self, day: str, expected: int | None, complete: bool):
        self.db.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", ("event:" + self.shop,))
        return self.db.execute(
            """INSERT INTO reconciliation(shop,day,expected,delivered,complete)
            SELECT %s,%s,%s,coalesce(sum(quantity),0),%s FROM order_event WHERE shop=%s AND kind='delivery' AND occurred_at::date=%s
            ON CONFLICT(shop,day) DO UPDATE SET expected=coalesce(excluded.expected,reconciliation.expected),
              delivered=excluded.delivered,complete=CASE WHEN excluded.expected IS NULL THEN reconciliation.complete ELSE excluded.complete END,checked_at=now()
            RETURNING day,expected,delivered,complete""",
            (self.shop, day, expected, complete, self.shop, day),
        ).fetchone()

    def reconcile_daily(self):
        yesterday = self.db.execute("SELECT CURRENT_DATE-1 AS day").fetchone()["day"]
        if not self.db.execute(
            "SELECT 1 FROM reconciliation WHERE shop=%s AND day=%s", (self.shop, yesterday)
        ).fetchone():
            self.reconcile(yesterday, None, False)
        self.db.execute(
            """UPDATE reconciliation r SET delivered=(SELECT coalesce(sum(quantity),0)
            FROM order_event e WHERE e.shop=r.shop AND e.kind='delivery' AND e.occurred_at::date=r.day),checked_at=now()
            WHERE r.shop=%s AND checked_at<now()-interval '1 day'""",
            (self.shop,),
        )

    def current(self) -> bool:
        return self.db.execute(
            """SELECT coalesce(bool_and(complete AND expected IS NOT NULL AND
                abs(delivered-expected)<=0.01 * expected), false)
                AND max(day)=CURRENT_DATE-1 AND count(*)=CURRENT_DATE-min(day) AS ok
            FROM reconciliation WHERE shop=%s AND day>=CURRENT_DATE-30 AND day<CURRENT_DATE""",
            (self.shop,),
        ).fetchone()["ok"]
