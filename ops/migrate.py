import hashlib
from pathlib import Path

import psycopg

from fit.settings import database_url


def migrate(dsn: str):
    paths = sorted(Path("migrations").glob("*.sql"))
    names = [path.name for path in paths]
    if not names or any(not name.startswith(f"{i:03d}_") for i, name in enumerate(names, 1)):
        raise RuntimeError("incomplete migration set")
    with psycopg.connect(dsn) as db:
        db.execute("SELECT pg_advisory_xact_lock(hashtext('denim-schema'))")
        db.execute(
            "CREATE TABLE IF NOT EXISTS migration(name text PRIMARY KEY, digest text NOT NULL, applied_at timestamptz DEFAULT now())"
        )
        applied = dict(db.execute("SELECT name,digest FROM migration"))
        if sorted(applied) != names[: len(applied)]:
            raise RuntimeError("incompatible migration history")
        for path in paths:
            sql = path.read_bytes()
            digest = hashlib.sha256(sql).hexdigest()
            if path.name in applied:
                if applied[path.name] != digest:
                    raise RuntimeError(f"changed migration {path.name}")
                continue
            db.execute(sql.decode())
            db.execute("INSERT INTO migration(name,digest) VALUES (%s,%s)", (path.name, digest))


if __name__ == "__main__":
    migrate(database_url())
