from datetime import date

from fit.service.ports import Actor


class PgMonitoring:
    def __init__(self, db, actor: Actor):
        self.db = db
        self.shop = actor.shop
        self.session = actor.session

    def count_visit(self):
        self.db.execute(
            """WITH once AS (
            UPDATE access_session SET counted=true WHERE shop=%s AND session_id=%s AND NOT counted RETURNING shop)
            INSERT INTO usage_day(shop,day,visits) SELECT shop,current_date,1 FROM once
            ON CONFLICT(shop,day) DO UPDATE SET visits=usage_day.visits+1""",
            (self.shop, self.session),
        )

    def usage(self, start: date, end: date):
        args = (self.shop, start, end)
        counts = self.db.execute(
            """SELECT coalesce(sum(visits),0)::bigint AS visits,
            coalesce(sum(compared),0)::bigint AS comparisons,
            coalesce(sum(recommended),0)::bigint AS recommendations,
            coalesce(sum(prompted),0)::bigint AS prompts,
            coalesce(sum(abstained),0)::bigint AS refusals
            FROM usage_day WHERE shop=%s AND day>=%s AND day<%s""",
            args,
        ).fetchone()
        units = self.db.execute(
            """SELECT coalesce(sum(quantity) FILTER(WHERE kind='purchase'),0) AS ordered_units,
            coalesce(sum(quantity) FILTER(WHERE kind='cancel'),0) AS cancelled_units,
            coalesce(sum(quantity) FILTER(WHERE kind='delivery'),0) AS delivered_units
            FROM order_event WHERE shop=%s AND occurred_at>=%s AND occurred_at<%s AND occurred_at<=now()""",
            args,
        ).fetchone()
        return counts | units

    def indicators(self):
        args = (self.shop,)
        jobs = self.db.execute(
            """SELECT count(*) FILTER(WHERE state='pending') AS pending,
            count(*) FILTER(WHERE state='running') AS running,
            count(*) FILTER(WHERE state='failed') AS failed,
            coalesce(extract(epoch FROM now()-min(created_at)
            FILTER(WHERE state IN ('pending','running'))),0)::int AS oldest_seconds
            FROM job WHERE shop=%s""",
            args,
        ).fetchone()
        model = self.db.execute(
            """SELECT count(*) AS attempts,count(*) FILTER(WHERE shown) AS shown,
            count(*) FILTER(WHERE failure IS NOT NULL) AS failures,
            count(*) FILTER(WHERE failure='timeout') AS timeouts,
            count(*) FILTER(WHERE same_first=false) AS different_first,
            coalesce(sum(latency_ms),0) AS total_ms,
            percentile_disc(0.95) WITHIN GROUP (ORDER BY latency_ms) AS p95_ms
            FROM scoring_run JOIN decision USING(shop,decision_id)
            WHERE shop=%s AND created_at>=now()-interval '1 day'""",
            args,
        ).fetchone()
        distribution = self.db.execute(
            """SELECT coalesce(v.size,'unknown') AS size,
            coalesce(sum(e.quantity) FILTER(WHERE e.occurred_at>=current_date-7),0) AS recent,
            coalesce(sum(e.quantity) FILTER(WHERE e.occurred_at<current_date-7),0) AS previous
            FROM order_event e JOIN order_line l USING(shop,line_id)
            LEFT JOIN decision d ON l.shop=d.shop AND l.decision_id=d.decision_id
            LEFT JOIN variant v ON v.shop=l.shop AND v.version=coalesce(d.catalog_version,l.catalog_version)
              AND v.sku=l.sku
            WHERE e.shop=%s AND e.kind='delivery' AND e.occurred_at>=current_date-14
              AND e.occurred_at<current_date GROUP BY 1 ORDER BY 1""",
            args,
        ).fetchall()
        source = self.db.execute(
            """SELECT max(day) FILTER(WHERE complete) AS last_complete,
            coalesce(sum(abs(expected-delivered)),0)::bigint AS delivery_gap,
            count(*) FILTER(WHERE NOT complete OR expected IS NULL) AS incomplete_days
            FROM reconciliation WHERE shop=%s AND day>=current_date-30 AND day<current_date""",
            args,
        ).fetchone()
        return {"queue": jobs, "model_24h": model, "sizes": distribution, "source": source}

    def expire(self) -> int:
        changed = self.db.execute(
            """WITH due AS (SELECT d.decision_id FROM decision d JOIN shop s USING(shop)
            WHERE d.shop=%s AND NOT expired AND created_at<now()-s.retention_days*interval '1 day'
            ORDER BY created_at LIMIT 500 FOR UPDATE OF d SKIP LOCKED),
            expired_rows AS (UPDATE decision SET expired=true,sources='{}',reason=NULL,fallback=NULL
            WHERE shop=%s AND decision_id IN (SELECT decision_id FROM due) RETURNING shop,decision_id),
            removed AS (DELETE FROM scoring_run t USING expired_rows e WHERE t.shop=e.shop AND t.decision_id=e.decision_id)
            SELECT count(*) AS n FROM expired_rows""",
            (self.shop, self.shop),
        ).fetchone()
        return changed["n"]

    def expired_upload(self) -> tuple[int, str] | None:
        row = self.db.execute(
            """SELECT id,object_key FROM job WHERE shop=%s AND kind='import'
             AND state IN ('done','failed') AND uploaded_at<now()-interval '24 hours' AND cleared_at IS NULL
             ORDER BY uploaded_at LIMIT 1 FOR UPDATE SKIP LOCKED""",
            (self.shop,),
        ).fetchone()
        return (row["id"], row["object_key"]) if row else None

    def cleared(self, job_id: int):
        self.db.execute(
            "UPDATE job SET cleared_at=now() WHERE shop=%s AND id=%s", (self.shop, job_id)
        )
