import hashlib
import json
import subprocess
from pathlib import Path
from time import perf_counter

from psycopg import connect, sql

from fit.domain.fit import Garment, Measurement, Request, Zone
from fit.repository.pg import Database
from fit.service.access import Access, Credentials
from fit.service.analytics import Analytics
from fit.service.cases import Recommend
from fit.service.ports import Actor
from ops.dev import cluster, executable
from ops.migrate import migrate


def snapshot(dsn: str) -> dict:
    result = {}
    with connect(dsn) as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        db.execute("SET LOCAL TIME ZONE 'UTC'")
        names = db.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename"
        ).fetchall()
        for (table,) in names:
            statement = sql.SQL(
                'SELECT to_jsonb(t)::text COLLATE "C" AS doc FROM {} t ORDER BY 1'
            ).format(sql.Identifier(table))
            digest = hashlib.sha256()
            count = 0
            for (row,) in db.execute(statement):
                digest.update(row.encode() + b"\n")
                count += 1
            result[table] = (count, digest.hexdigest())
    return result


def rehearsal(state: Path, source: str, shop: Credentials) -> dict:
    before = snapshot(source)
    dump = state / "recovery.dump"
    start = perf_counter()
    subprocess.run(
        [
            executable("pg_dump"),
            "-Fc",
            "--no-owner",
            "--no-privileges",
            "-d",
            source,
            "-f",
            str(dump),
        ],
        check=True,
    )
    backup_time = perf_counter() - start
    target = state / "isolated"
    target.mkdir(mode=0o700)
    start = perf_counter()
    with cluster(target) as recovered:
        subprocess.run(
            [
                executable("pg_restore"),
                "--exit-on-error",
                "--no-owner",
                "--no-privileges",
                "-d",
                recovered,
                str(dump),
            ],
            check=True,
        )
        after = snapshot(recovered)
        if before != after:
            raise RuntimeError("restore data mismatch")
        migrate(recovered)
        db = Database(recovered)
        with db.pool:
            actor = Actor("sample", "checks", "isolated", "analyst")
            result = Analytics(db.transaction).summary(actor)
            if result["experiment"]["gain"] != 20:
                raise RuntimeError("profit mismatch")
            with db.pool.connection() as conn:
                deliveries = conn.execute(
                    "SELECT sum(quantity) AS n FROM order_event WHERE kind='delivery'"
                ).fetchone()["n"]
                if deliveries != 80:
                    raise RuntimeError("delivery mismatch")
                conn.execute("DELETE FROM access_session")
            access = Access(db.transaction, {"sample": shop})
            merchant = access.merchant("sample", shop.integration_key)
            session = access.issue(merchant, "check", "https://shop.example")
            visitor = access.authenticate(session["access_token"], "https://shop.example")
            req = Request(
                "B-410-blue", Garment(Measurement(Zone.WAIST, 390), Measurement(Zone.INSEAM, 810))
            )
            answer = Recommend(db.transaction).execute(visitor, "restored", req)
            if answer["status"] != "compare" or answer["candidates"][0]["sku"] != "B410-30-32":
                raise RuntimeError("restored selection")
            if Recommend(db.transaction).execute(visitor, "restored", req) != answer:
                raise RuntimeError("restored replay")
            elapsed = perf_counter() - start
    return {
        "backup_seconds": round(backup_time, 3),
        "recovery_seconds_including_initialization_and_smoke": round(elapsed, 3),
        "snapshot_bytes": dump.stat().st_size,
        "tables_compared": len(before),
        "row_counts": {k: x[0] for k, x in before.items()},
        "source_and_restored_sha256": hashlib.sha256(
            json.dumps(before, sort_keys=True).encode()
        ).hexdigest(),
        "synthetic_deliveries": deliveries,
        "gain_rub": result["experiment"]["gain"],
        "sku": answer["candidates"][0]["sku"],
        "replay_equal": True,
    }
