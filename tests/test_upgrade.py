from pathlib import Path
from shutil import copyfile

import psycopg
import pytest
from psycopg.rows import dict_row

from fit.repository.embed import PgEmbed
from fit.service.ports import Actor, Forbidden
from ops.migrate import migrate


@pytest.fixture
def releases(tmp_path, monkeypatch):
    scripts = sorted(Path("migrations").resolve().glob("*.sql"))
    monkeypatch.chdir(tmp_path)
    local = Path("migrations")
    local.mkdir()

    def install(start, end):
        for path in scripts[start - 1 : end]:
            copyfile(path, local / path.name)

    return install


def test_upgrading_a_live_catalog_does_not_restore_old_access(releases, schema_dsn):
    releases(1, 13)
    migrate(schema_dsn)
    with psycopg.connect(schema_dsn) as db:
        db.execute("INSERT INTO shop(shop) VALUES ('sample')")
        db.execute("INSERT INTO catalog(shop,version,digest) VALUES ('sample','c1','first')")
        db.execute("UPDATE shop SET active_version='c1'")
        db.execute("INSERT INTO storefront VALUES ('sample','https://shop.example')")
        db.execute("INSERT INTO staff(shop,owner_id,role) VALUES ('sample','operator','admin')")
    releases(14, 17)
    migrate(schema_dsn)
    with psycopg.connect(schema_dsn) as db:
        db.execute(
            """INSERT INTO access_session(shop,session_id,origin,owner_id,role,token_hash)
            VALUES ('sample','s1','https://shop.example','guest/1','guest','old')"""
        )
        db.execute(
            """INSERT INTO showcase(shop,revision,draft,live,published_at,visible)
            VALUES ('sample',2,'{}','{}',now(),true)"""
        )
        db.execute("INSERT INTO embed_context VALUES ('sample','s1','jeans','c1',now())")
    releases(18, 18)
    fault = Path("migrations/019_incomplete.sql")
    fault.write_text("SELECT 1/0;")
    with pytest.raises(psycopg.errors.DivisionByZero):
        migrate(schema_dsn)
    with psycopg.connect(schema_dsn) as db:
        assert db.execute("SELECT count(*) FROM migration").fetchone() == (17,)
        assert "guest_generation" not in [
            c.name for c in db.execute("SELECT * FROM shop").description
        ]
    fault.unlink()
    migrate(schema_dsn)
    migrate(schema_dsn)
    with psycopg.connect(schema_dsn, row_factory=dict_row) as db:
        assert db.execute("SELECT count(*) AS n FROM migration").fetchone()["n"] == 18
        assert db.execute("SELECT active_version FROM shop").fetchone()["active_version"] == "c1"
        assert (
            db.execute("SELECT role FROM staff WHERE owner_id='operator'").fetchone()["role"]
            == "admin"
        )
        card = PgEmbed(db, Actor("sample", "s1", "guest/1", "guest"))
        assert card.live()["guest_generation"] == 0
        with pytest.raises(Forbidden, match="inactive"):
            card.scope()
        db.execute("UPDATE embed_context SET generation=0 WHERE session_id='s1'")
        assert card.scope() == "jeans"
        db.execute("UPDATE shop SET enabled=true")
        assert card.scope() == "jeans"
        db.execute("UPDATE shop SET enabled=false")
        db.execute("UPDATE shop SET enabled=true")
        assert card.live()["guest_generation"] == 2
        with pytest.raises(Forbidden, match="inactive"):
            card.scope()


def test_refuse_missing_edited_or_older_migrations(releases, schema_dsn):
    with pytest.raises(RuntimeError, match="incomplete migration set"):
        migrate(schema_dsn)
    releases(1, 1)
    releases(3, 3)
    with pytest.raises(RuntimeError, match="incomplete migration set"):
        migrate(schema_dsn)
    releases(2, 2)
    migrate(schema_dsn)
    last = Path("migrations/003_access.sql")
    last.write_bytes(last.read_bytes() + b"\n")
    with pytest.raises(RuntimeError, match="changed migration"):
        migrate(schema_dsn)
    last.unlink()
    with pytest.raises(RuntimeError, match="incompatible migration history"):
        migrate(schema_dsn)
    releases(3, 3)
    migrate(schema_dsn)
