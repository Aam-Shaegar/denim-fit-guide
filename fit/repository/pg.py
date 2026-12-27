from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime

from psycopg import Connection, OperationalError
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool, PoolClosed, PoolTimeout

from fit.domain.features import Features
from fit.domain.fit import FitScore, Garment, Measurement, Method, Variant, VariantKey, Zone
from fit.repository.analytics import PgAnalysis
from fit.repository.embed import PgEmbed
from fit.repository.inventory import PgInventory, record_stock
from fit.repository.monitoring import PgMonitoring
from fit.repository.office import PgOffice
from fit.repository.orders import PgEvents
from fit.repository.people import PgOperations, PgProfiles
from fit.repository.sessions import PgSessions
from fit.repository.showcase import PgShowcase
from fit.service.ports import (
    Actor,
    Conflict,
    Forbidden,
    Job,
    Missing,
    Problem,
    Snapshot,
    Unavailable,
)
from fit.service.rollout import Release, Trial


class Scoped:
    def __init__(self, db: Connection, actor: Actor):
        self.db = db
        self.actor = actor
        self.shop = actor.shop


class PgCatalogRepository(Scoped):
    def snapshot(self, style: str) -> Snapshot:
        shop = self.db.execute(
            "SELECT active_version,enabled FROM shop WHERE shop=%s", (self.shop,)
        ).fetchone()
        if not shop:
            raise Missing("shop")
        if not shop["enabled"] and self.actor.role == "shopper":
            return Snapshot(None, [])
        version = shop["active_version"]
        rows = self.db.execute(
            """SELECT v.*, m.zone,m.mm,m.tolerance,m.method,m.source
            FROM variant v JOIN measurement m USING(shop,version,sku)
            WHERE v.shop=%s AND v.version=%s AND v.style_id=%s
            AND NOT EXISTS (SELECT 1 FROM quarantine q WHERE q.shop=v.shop AND q.batch=v.batch)
            AND v.valid_from<=CURRENT_DATE AND CURRENT_DATE<v.valid_until ORDER BY v.sku""",
            (self.shop, version, style),
        ).fetchall()
        groups = {}
        for row in rows:
            zone = Zone(row["zone"])
            _, zones = groups.setdefault(row["sku"], (row, {}))
            zones[zone] = Measurement(
                zone, row["mm"], row["tolerance"], Method(row["method"]), row["source"]
            )
        items = []
        for sku, (r, zones) in groups.items():
            key = VariantKey(self.shop, style, r["color"], r["batch"], r["size"])
            garment = Garment(**zones, cut=r["cut"], stretch=r["stretch"])
            items.append(
                Variant(
                    key,
                    sku,
                    r["brand"],
                    garment,
                    r["scale"],
                    r["region"],
                    r["valid_from"],
                    r["valid_until"],
                )
            )
        return Snapshot(version, items)

    def enqueue(self, digest: str, object_key: str) -> str:
        row = self.db.execute(
            """INSERT INTO job(shop,kind,dedup,object_key) VALUES(%s,'import',%s,%s)
          ON CONFLICT(shop,kind,dedup) DO UPDATE SET
          uploaded_at=now(), cleared_at=NULL,
          state=CASE WHEN job.state='failed' THEN 'pending' ELSE job.state END,
          ready_at=CASE WHEN job.state='failed' THEN now() ELSE job.ready_at END RETURNING id""",
            (self.shop, digest, object_key),
        ).fetchone()
        return str(row["id"])

    def lease(self) -> Job | None:
        if self.db.execute(
            "SELECT 1 FROM shop WHERE shop=%s AND (suspended OR EXISTS (SELECT 1 FROM experiment WHERE shop=%s AND state='running'))",
            (self.shop, self.shop),
        ).fetchone():
            return None
        row = self.db.execute(
            """UPDATE job SET state='running',attempts=attempts+1,ready_at=now()+interval '2 minutes'
            WHERE shop=%s AND id=(SELECT id FROM job WHERE shop=%s AND kind='import'
             AND state IN ('running','pending') AND ready_at<=now() ORDER BY id LIMIT 1
             FOR UPDATE SKIP LOCKED) RETURNING id,dedup,object_key,attempts""",
            (self.shop, self.shop),
        ).fetchone()
        return Job(row["id"], row["dedup"], row["object_key"], row["attempts"]) if row else None

    def retry(self, job: Job):
        self.db.execute(
            """UPDATE job SET state=CASE WHEN attempts>=5 THEN 'failed' ELSE 'pending' END,
            ready_at=now()+interval '10 seconds' * attempts WHERE shop=%s AND id=%s AND attempts=%s AND state='running'""",
            (self.shop, job.id, job.attempt),
        )

    def publish(self, job: Job, items: list[Variant], errors: list[Problem]):
        lease = self.db.execute(
            "SELECT state,attempts,replacement,stock_time FROM job WHERE shop=%s AND id=%s FOR UPDATE",
            (self.shop, job.id),
        ).fetchone()
        if not lease or lease["state"] != "running" or lease["attempts"] != job.attempt:
            raise Conflict("lease")
        state = self.db.execute(
            "SELECT active_version,suspended FROM shop WHERE shop=%s FOR UPDATE", (self.shop,)
        ).fetchone()
        if (
            state["suspended"]
            or self.db.execute(
                "SELECT 1 FROM experiment WHERE shop=%s AND state='running'", (self.shop,)
            ).fetchone()
        ):
            self.db.execute(
                "UPDATE job SET state='pending',ready_at=now(),attempts=greatest(0,attempts-1) WHERE shop=%s AND id=%s",
                (self.shop, job.id),
            )
            return
        newer = self.db.execute(
            "SELECT 1 FROM job WHERE shop=%s AND id>%s AND kind='import' AND state='done' AND result LIKE 'c%%'",
            (self.shop, job.id),
        ).fetchone()
        with self.db.cursor() as cur:
            cur.executemany(
                "INSERT INTO issue(shop,job_id,row_number,batch,problem) VALUES(%s,%s,%s,%s,%s)",
                [(self.shop, job.id, e.number, e.batch, e.reason) for e in errors],
            )
        replacement = lease["replacement"]
        outdated = replacement["base"] != state["active_version"] if replacement else bool(newer)
        applied = kept = None
        result = "obsolete" if outdated else "invalid"
        if items and not outdated and not (replacement and errors):
            result = self.insert_version(job.digest, items)
            if replacement:
                quantities = replacement["stock"]
                applied = record_stock(self.db, self.shop, quantities, lease["stock_time"])
                kept = len(quantities) - applied
        self.db.execute(
            """UPDATE job SET state='done',result=%s,stock_applied=%s,stock_kept=%s,
            replacement=NULL,stock_time=NULL WHERE shop=%s AND id=%s""",
            (result, applied, kept, self.shop, job.id),
        )

    def insert_version(self, digest: str, items: list[Variant]) -> str:
        row = self.db.execute(
            "UPDATE shop SET next_version=next_version+1 WHERE shop=%s RETURNING next_version-1 AS seq",
            (self.shop,),
        ).fetchone()
        version = "c" + str(row["seq"])
        self.db.execute(
            "INSERT INTO catalog(shop,version,digest) VALUES(%s,%s,%s)",
            (self.shop, version, digest),
        )
        variants = []
        measurements = []
        for v in items:
            if v.key.shop != self.shop:
                raise Conflict("shop")
            variants.append(
                (
                    self.shop,
                    version,
                    v.sku,
                    v.key.style_id,
                    v.key.color,
                    v.key.batch,
                    v.key.size,
                    v.brand,
                    v.scale,
                    v.region,
                    v.garment.cut,
                    v.garment.stretch,
                    v.valid_from,
                    v.valid_until,
                )
            )
            for z in Zone:
                if m := getattr(v.garment, z):
                    measurements.append(
                        (
                            self.shop,
                            version,
                            v.sku,
                            z.value,
                            m.mm,
                            m.tolerance,
                            m.method.value,
                            m.source,
                        )
                    )
        with self.db.cursor() as cur:
            cur.executemany(
                "INSERT INTO variant VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)", variants
            )
            cur.executemany(
                "INSERT INTO measurement VALUES (%s,%s,%s,%s,%s,%s,%s,%s)", measurements
            )
        self.db.execute("UPDATE shop SET active_version=%s WHERE shop=%s", (version, self.shop))
        return version


class PgDecisionStore(Scoped):
    def claim(self, key: str, digest: str) -> dict | None:
        args = (self.shop, self.actor.session, key)
        new = self.db.execute(
            """INSERT INTO replay(shop,session_id,request_key,fingerprint)
            VALUES(%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING state""",
            (*args, digest),
        ).fetchone()
        if new:
            return None
        row = self.db.execute(
            """SELECT fingerprint,answer FROM replay
            WHERE shop=%s AND session_id=%s AND request_key=%s AND expires_at>now() FOR UPDATE""",
            args,
        ).fetchone()
        if not row or row["fingerprint"] != digest or row["answer"] is None:
            raise Conflict("idempotency")
        return row["answer"]

    def release(self):
        row = self.db.execute(
            "SELECT version,mode,brands FROM rollout WHERE shop=%s AND mode!='off'", (self.shop,)
        ).fetchone()
        return Release(**row) if row else None

    def record_trial(self, decision_id: str, trial: Trial):
        self.db.execute(
            """INSERT INTO scoring_run(shop,decision_id,version,mode,latency_ms,shown,same_first,failure,proposed_status,proposed_sku,brand)
            VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (
                self.shop,
                decision_id,
                trial.release.version,
                trial.release.mode,
                trial.latency,
                trial.shown,
                trial.same_first,
                trial.failure,
                trial.proposed_status,
                trial.proposed_sku,
                trial.brand,
            ),
        )

    def capture(
        self, decision_id: str, features: list[Features], scores: dict[str, FitScore] | None
    ):
        allowed = self.db.execute(
            """SELECT 1 FROM profile WHERE shop=%s AND owner_id=%s AND training
             AND deleted_at IS NULL FOR SHARE""",
            (self.shop, self.actor.owner),
        ).fetchone()
        if not allowed:
            return
        with self.db.cursor() as cur:
            cur.executemany(
                """INSERT INTO training_input(shop,owner_id,decision_id,sku,features,predicted_fit,predicted_risk)
                VALUES(%s,%s,%s,%s,%s,%s,%s)""",
                [
                    (
                        self.shop,
                        self.actor.owner,
                        decision_id,
                        f.sku,
                        Jsonb(asdict(f)),
                        scores[f.sku].fit if scores else None,
                        scores[f.sku].risk if scores else None,
                    )
                    for f in features
                ],
            )

    def hip_rating(self) -> str | None:
        row = self.db.execute(
            """SELECT e.payload->'ratings'->>'hip' AS rating
            FROM history_link h JOIN profile p USING(shop,owner_id)
            JOIN order_line l USING(shop,decision_id) JOIN order_event e USING(shop,line_id)
            WHERE h.shop=%s AND h.owner_id=%s AND p.history AND p.deleted_at IS NULL
            AND e.kind='feedback' AND e.payload->'ratings'->>'hip' IS NOT NULL AND e.occurred_at<=now()
            AND EXISTS (SELECT 1 FROM order_event d WHERE d.shop=l.shop AND d.line_id=l.line_id
                AND d.kind='delivery' AND d.occurred_at<=e.occurred_at)
            ORDER BY e.occurred_at DESC,e.received_at DESC LIMIT 1""",
            (self.shop, self.actor.owner),
        ).fetchone()
        return row["rating"] if row else None

    def complete(self, key: str, result: dict):
        self.db.execute(
            """INSERT INTO decision(shop,decision_id,catalog_version,policy_version,model_version,
            status,reason,fallback,method,sources) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (
                self.shop,
                result["decision_id"],
                result["catalog_version"],
                result["policy_version"],
                result["model_version"],
                result["status"],
                result["reason"],
                result["fallback"],
                result["method"],
                [c["source"] for c in result["candidates"]],
            ),
        )
        if self.actor.role != "guest":
            self.db.execute(
                """INSERT INTO history_link(shop,owner_id,decision_id)
                SELECT shop,owner_id,%s FROM profile WHERE shop=%s AND owner_id=%s AND history AND deleted_at IS NULL
                FOR SHARE""",
                (result["decision_id"], self.shop, self.actor.owner),
            )
        updated = self.db.execute(
            """UPDATE replay SET answer=%s,state='done' WHERE shop=%s AND session_id=%s AND request_key=%s AND state='processing'""",
            (Jsonb(result), self.shop, self.actor.session, key),
        )
        if updated.rowcount != 1:
            raise Conflict("claim")


class PgStock(Scoped):
    def check(self, sku: str) -> int:
        row = self.db.execute(
            "SELECT quantity FROM stock WHERE shop=%s AND sku=%s", (self.shop, sku)
        ).fetchone()
        return row["quantity"] if row else 0

    def update(self, sku: str, quantity: int, observed_at: datetime):
        self.db.execute(
            """INSERT INTO stock VALUES(%s,%s,%s,%s) ON CONFLICT(shop,sku) DO UPDATE
            SET quantity=excluded.quantity,observed_at=excluded.observed_at WHERE stock.observed_at<excluded.observed_at""",
            (self.shop, sku, quantity, observed_at),
        )


class PgUnit:
    def __init__(self, db: Connection, actor: Actor):
        self.catalog = PgCatalogRepository(db, actor)
        self.decisions = PgDecisionStore(db, actor)
        self.stock = PgStock(db, actor)
        self.office = PgOffice(db, actor)
        self.showcase = PgShowcase(db, actor)
        self.inventory = PgInventory(db, actor)
        self.embed = PgEmbed(db, actor)
        self.sessions = PgSessions(db, actor)
        self.events = PgEvents(db, actor)
        self.monitoring = PgMonitoring(db, actor)
        self.analysis = PgAnalysis(db, actor)
        self.operations = PgOperations(db, actor)
        self.profiles = PgProfiles(db, actor)


class Database:
    def __init__(self, dsn: str, maximum: int = 20):
        self.pool = ConnectionPool(
            dsn,
            min_size=1,
            max_size=maximum,
            timeout=2,
            open=False,
            kwargs={
                "row_factory": dict_row,
                "options": conninfo_to_dict(dsn).get("options", "")
                + " -c timezone=UTC -c statement_timeout=5000 -c idle_in_transaction_session_timeout=10000",
            },
        )

    def verify_role(self):
        with self.pool.connection() as conn:
            row = conn.execute(
                """SELECT r.rolsuper OR r.rolbypassrls OR r.rolcreaterole OR r.rolcreatedb OR EXISTS(
                SELECT 1 FROM pg_class c WHERE c.relnamespace=current_schema()::regnamespace
                AND c.relkind='r' AND (pg_has_role(c.relowner,'USAGE') OR
                (c.relname!='migration' AND NOT c.relrowsecurity))) AS unsafe
                FROM pg_roles r WHERE rolname=current_user"""
            ).fetchone()
            if not row or row["unsafe"]:
                raise RuntimeError("runtime database role or row policy")

    @contextmanager
    def transaction(self, actor: Actor, *, consistent=False, revoking=False):
        try:
            with self.pool.connection() as conn, conn.transaction():
                if consistent:
                    conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
                conn.execute("SELECT set_config('app.shop',%s,true)", (actor.shop,))
                if actor.authenticated and revoking:
                    conn.execute(
                        """SELECT session_id FROM access_session
                        WHERE shop=%s AND owner_id=%s AND role=%s ORDER BY session_id FOR UPDATE""",
                        (actor.shop, actor.owner, actor.role),
                    ).fetchall()
                if (
                    actor.authenticated
                    and not conn.execute(
                        """SELECT 1 FROM access_session WHERE shop=%s AND session_id=%s AND role=%s AND owner_id=%s AND expires_at>now() FOR KEY SHARE""",
                        (actor.shop, actor.session, actor.role, actor.owner),
                    ).fetchone()
                ):
                    raise Forbidden("session")
                yield PgUnit(conn, actor)
        except (OperationalError, PoolClosed, PoolTimeout) as exc:
            raise Unavailable("database") from exc
