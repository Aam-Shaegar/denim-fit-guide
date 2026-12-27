import argparse
import os
from pathlib import Path

from psycopg import connect
from psycopg.rows import dict_row

from fit.factory import merchants
from fit.repository.pg import PgUnit
from fit.service.access import Credentials
from fit.service.office import issue, office_config
from fit.service.ports import Actor, Conflict, Forbidden
from fit.settings import database_url, shop_name
from fit.transport.office import Invitation
from ops.tenant import setup


def provision(db, shops: dict[str, Credentials], action: str, shop: str, owner: str):
    origin, _ = office_config(shops, shop_name(shop))
    Invitation(owner=owner, role="admin")
    if owner in (shops[shop].factors or {}):
        raise Conflict("external_account")
    if action == "init":
        setup(db, shop, owner, origin)
        db.execute("UPDATE shop SET enabled=false,integration_enabled=false WHERE shop=%s", (shop,))
    elif action in {"connect", "reset"}:
        db.execute("SELECT set_config('app.shop',%s,true)", (shop,))
        if not db.execute(
            "SELECT 1 FROM shop WHERE shop=%s AND NOT suspended FOR UPDATE", (shop,)
        ).fetchone():
            raise Forbidden("shop")
        db.execute(
            "INSERT INTO storefront(shop,origin) VALUES(%s,%s) ON CONFLICT DO NOTHING",
            (shop, origin),
        )
    else:
        raise ValueError("action")
    operator = db.execute("SELECT current_user AS name").fetchone()["name"]
    unit = PgUnit(db, Actor(shop, "", operator, "provision"))
    previous = None
    if action == "reset":
        current = db.execute(
            "SELECT changed_at FROM office_account WHERE shop=%s AND owner_id=%s",
            (shop, owner),
        ).fetchone()
        if not current:
            raise Conflict("unknown_account")
        previous = current["changed_at"]
    return issue(unit, origin, owner, "admin", previous)


def write_invite(dsn: str, shops, action: str, shop: str, owner: str, out: Path):
    with open(
        out, "x", encoding="utf-8", opener=lambda n, flags: os.open(n, flags, 0o600)
    ) as stream:
        try:
            with connect(dsn, row_factory=dict_row) as db:
                result = provision(db, shops, action, shop, owner)
                stream.write(result["link"] + "\n")
                stream.flush()
                os.fsync(stream.fileno())
        except Exception:
            if os.path.samestat(out.lstat(), os.fstat(stream.fileno())):
                out.unlink()
            raise
    return result["expires_at"]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("init", "connect", "reset"))
    parser.add_argument("shop")
    parser.add_argument("--owner", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        until = write_invite(
            database_url(), merchants(), args.action, args.shop, args.owner, args.out
        )
    except FileExistsError:
        parser.error("Укажите другой путь. Файл уже существует.")
    except (Conflict, Forbidden, ValueError) as error:
        parser.error(f"Проверьте магазин и права администратора ({type(error).__name__}).")
    print("Ссылка сохранена в закрытом файле. Срок действия до", until.isoformat())


if __name__ == "__main__":
    main()
