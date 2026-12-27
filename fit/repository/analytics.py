from uuid import uuid4

from fit.service.ports import Actor, Conflict, Forbidden


class PgAnalysis:
    def __init__(self, db, actor: Actor):
        self.db = db
        self.shop = actor.shop

    def enabled(self):
        return self.db.execute("SELECT enabled FROM shop WHERE shop=%s", (self.shop,)).fetchone()[
            "enabled"
        ]

    def frozen(self):
        return bool(
            self.db.execute(
                "SELECT 1 FROM experiment WHERE shop=%s AND state='running'", (self.shop,)
            ).fetchone()
        )

    def ready(self):
        return self.db.execute(
            """WITH latest AS (
            SELECT DISTINCT ON (payload->>'corrects') payload->>'corrects' AS original,
            payload->>'reason' AS reason FROM order_event WHERE shop=%s AND kind='correct'
            AND received_at<=now() AND occurred_at<=now()
            ORDER BY payload->>'corrects',received_at DESC,event_id DESC)
            SELECT EXISTS (SELECT 1 FROM reconciliation WHERE shop=%s AND complete
              AND expected>0 AND day BETWEEN CURRENT_DATE-90 AND CURRENT_DATE-1)
              AND coalesce(sum(e.quantity) FILTER (WHERE coalesce(
              CASE WHEN c.original IS NOT NULL THEN c.reason ELSE e.payload->>'reason' END,
              'unknown')='unknown'),0) <= 0.1 * coalesce(sum(e.quantity),0) AS ok
            FROM order_event e LEFT JOIN latest c ON e.event_id=c.original
            WHERE e.shop=%s AND e.kind IN ('return','exchange')
            AND e.occurred_at BETWEEN now()-interval '90 days' AND now() AND e.received_at<=now()""",
            (self.shop, self.shop, self.shop),
        ).fetchone()["ok"]

    def plan(self, running=False):
        return self.db.execute(
            """SELECT * FROM experiment WHERE shop=%s AND (state='running' OR NOT %s)
            ORDER BY started DESC LIMIT 1 FOR SHARE""",
            (self.shop, running),
        ).fetchone()

    def start(self, code, salt, target, guard, cost, policy):
        shop = self.db.execute(
            "SELECT active_version,enabled FROM shop WHERE shop=%s FOR UPDATE", (self.shop,)
        ).fetchone()
        if not shop["enabled"] or not shop["active_version"] or self.plan(True):
            raise Conflict("experiment")
        inserted = self.db.execute(
            """INSERT INTO experiment(shop,code,salt,state,catalog_version,policy_version,model_version,required_per_arm,conversion_guard,cost_kopecks)
            SELECT %s,%s,%s,'running',%s,%s,(SELECT version FROM rollout WHERE shop=%s AND mode!='off'),%s,%s,%s
            ON CONFLICT DO NOTHING""",
            (self.shop, code, salt, shop["active_version"], policy, self.shop, target, guard, cost),
        )
        if not inserted.rowcount:
            raise Conflict("experiment")

    def stop(self, code):
        row = self.db.execute(
            "UPDATE experiment SET stopped=now(),state='closed' WHERE shop=%s AND code=%s AND state='running'",
            (self.shop, code),
        )
        if not row.rowcount:
            raise Conflict("experiment")

    def assign(self, code, identity, arm):
        return self.db.execute(
            """INSERT INTO assignment(shop,code,visitor_hash,visit_id,arm)
            VALUES(%s,%s,%s,%s,%s) ON CONFLICT(shop,code,visitor_hash) DO UPDATE SET arm=assignment.arm
            RETURNING arm,visit_id""",
            (self.shop, code, identity, uuid4().hex, arm),
        ).fetchone()

    def opened(self, code, identity):
        result = self.db.execute(
            """UPDATE assignment SET opened_at=coalesce(opened_at,now())
            WHERE shop=%s AND code=%s AND visitor_hash=%s AND arm='widget'""",
            (self.shop, code, identity),
        )
        if not result.rowcount:
            raise Forbidden("arm")

    def visitors(self, code):
        return self.db.execute(
            """WITH totals AS (
             SELECT l.visit_id,sum((e.payload->>'margin_kopecks')::bigint) AS margin,
              bool_or(e.kind='purchase') AS converted
             FROM order_line l JOIN order_event e USING(shop,line_id)
             WHERE l.shop=%s AND e.occurred_at<=now() AND e.received_at<=now()
             GROUP BY l.visit_id)
             SELECT a.visit_id,a.arm,a.opened_at IS NOT NULL AS opened,
             coalesce(t.margin,0) AS margin,coalesce(t.converted,false) AS converted
             FROM assignment a LEFT JOIN totals t USING(visit_id)
             WHERE a.shop=%s AND a.code=%s""",
            (self.shop, self.shop, code),
        ).fetchall()

    def lines(self, code=None):
        rows = self.db.execute(
            """SELECT l.line_id,l.visit_id,v.brand,v.style_id,v.batch,
            EXISTS(SELECT 1 FROM order_event e WHERE e.shop=l.shop AND e.line_id=l.line_id
                AND e.kind IN ('delivery','purchase','open')) AND NOT EXISTS
                (SELECT 1 FROM order_event e WHERE e.shop=l.shop AND e.line_id=l.line_id AND e.kind='cancel') AS pending
            FROM order_line l LEFT JOIN assignment a USING(shop,visit_id)
            LEFT JOIN decision d ON l.shop=d.shop AND l.decision_id=d.decision_id
            LEFT JOIN variant v ON v.shop=l.shop AND v.sku=l.sku AND v.version=coalesce(d.catalog_version,l.catalog_version)
            WHERE l.shop=%s AND (%s::text IS NULL OR a.code=%s)""",
            (self.shop, code, code),
        )
        return {r["line_id"]: r for r in rows if code or r["batch"]}
