import argparse
import json
import os
from pathlib import Path

from psycopg import connect
from psycopg.rows import dict_row

from fit.factory import merchants
from fit.settings import database_url, shop_name
from fit.transport.people import Domain, Grant


def setup(conn, shop: str, owner: str, origin: str):
    shop_name(shop)
    Domain(origin=origin, active=True)
    Grant(owner=owner, role="admin")
    conn.execute("SELECT set_config('app.shop',%s,true)", (shop,))
    if not conn.execute(
        "INSERT INTO shop(shop) VALUES(%s) ON CONFLICT DO NOTHING", (shop,)
    ).rowcount:
        raise ValueError("existing shop")
    conn.execute("INSERT INTO storefront(shop,origin) VALUES(%s,%s)", (shop, origin))
    conn.execute("INSERT INTO staff(shop,owner_id,role) VALUES(%s,%s,'admin')", (shop, owner))
    conn.execute(
        "INSERT INTO audit(shop,operator,action,target) VALUES(%s,current_user,'onboard',%s)",
        (shop, owner),
    )


def suspend(conn, shop: str):
    conn.execute("SELECT set_config('app.shop',%s,true)", (shop_name(shop),))
    changed = conn.execute(
        """UPDATE shop SET suspended=true,enabled=false,integration_enabled=false,revision=revision+1
        WHERE shop=%s AND NOT suspended""",
        (shop,),
    )
    if changed.rowcount:
        conn.execute("DELETE FROM access_session WHERE shop=%s", (shop,))
        conn.execute("UPDATE rollout SET mode='off',changed_at=now() WHERE shop=%s", (shop,))
        conn.execute(
            "INSERT INTO audit(shop,operator,action,target) VALUES(%s,current_user,'suspend',%s)",
            (shop, shop),
        )


def export(conn, shop: str, path: Path):
    conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
    conn.execute("SELECT set_config('app.shop',%s,true)", (shop_name(shop),))
    header = conn.execute(
        "SELECT shop,active_version,suspended FROM shop WHERE shop=%s", (shop,)
    ).fetchone()
    if not header:
        raise ValueError("unknown shop")
    with open(
        path, "x", encoding="utf-8", opener=lambda n, flags: os.open(n, flags, 0o600)
    ) as stream:
        stream.write(json.dumps(header) + "\n")
        for kind, query in (
            (
                "catalog",
                "SELECT version,created_at,digest FROM catalog WHERE shop=%s ORDER BY created_at",
            ),
            (
                "grid",
                "SELECT * FROM variant JOIN measurement USING(shop,version,sku) WHERE shop=%s ORDER BY version,sku,zone",
            ),
            ("usage", "SELECT * FROM usage_day WHERE shop=%s ORDER BY day"),
            ("reconciliation", "SELECT * FROM reconciliation WHERE shop=%s ORDER BY day"),
        ):
            with conn.cursor(name="export_" + kind) as cursor:
                cursor.execute(query, (shop,))
                for row in cursor:
                    stream.write(json.dumps({kind: row}, default=str, ensure_ascii=False) + "\n")
    conn.execute(
        "INSERT INTO audit(shop,operator,action,target) VALUES(%s,current_user,'export',%s)",
        (shop, shop),
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("onboard", "suspend", "export"))
    parser.add_argument("shop")
    parser.add_argument("--owner")
    parser.add_argument("--origin")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    with connect(database_url(), row_factory=dict_row) as db:
        if args.action == "onboard":
            cfg = merchants().get(args.shop)
            if not cfg or not args.origin or args.owner not in (cfg.factors or {}):
                parser.error("registered administrator factor and origin required")
            setup(db, args.shop, args.owner, args.origin)
        elif args.action == "export":
            if not args.out:
                parser.error("supply a new private destination")
            export(db, args.shop, args.out)
        else:
            suspend(db, args.shop)


if __name__ == "__main__":
    main()
