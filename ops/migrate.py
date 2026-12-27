import hashlib
from pathlib import Path

import psycopg

from fit.settings import database_url


def migrate(dsn: str):
    with psycopg.connect(dsn) as db:
        db.execute("SELECT pg_advisory_xact_lock(hashtext('denim-schema'))")
        db.execute(
            "CREATE TABLE IF NOT EXISTS migration(name text PRIMARY KEY, digest text NOT NULL, applied_at timestamptz DEFAULT now())"
        )
        for path in sorted(Path("migrations").glob("*.sql")):
            sql = path.read_bytes()
            digest = hashlib.sha256(sql).hexdigest()
            current = db.execute(
                "SELECT digest FROM migration WHERE name=%s", (path.name,)
            ).fetchone()
            if current:
                if current[0] != digest:
                    raise RuntimeError(f"changed migration {path.name}")
                continue
            db.execute(sql.decode())
            db.execute("INSERT INTO migration(name,digest) VALUES (%s,%s)", (path.name, digest))


if __name__ == "__main__":
    migrate(database_url())
