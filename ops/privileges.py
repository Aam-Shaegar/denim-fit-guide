import argparse

from psycopg import connect, sql
from psycopg.rows import dict_row

from fit.settings import database_url

ACCESS = {
    "api": {
        "SELECT": """migration embed_context catalog_mapping showcase office_account shop catalog variant measurement stock replay decision job issue storefront
        access_session staff audit profile reference_item training_input quarantine order_line order_event
        reconciliation history_link rollout scoring_run experiment assignment usage_day""",
        "INSERT": """embed_context catalog_mapping showcase office_account stock replay decision job issue storefront access_session staff audit profile reference_item
        training_input quarantine order_line order_event reconciliation history_link scoring_run experiment assignment usage_day""",
        "UPDATE": """catalog_mapping showcase office_account stock replay job issue access_session staff profile reference_item order_line
        reconciliation experiment assignment usage_day""",
        "DELETE": "office_account access_session replay storefront staff history_link training_input quarantine",
        "UPDATE (active_version,enabled,integration_enabled,retention_days,revision,guest_generation)": "shop",
    },
    "worker": {
        "SELECT": """shop stock job decision experiment profile history_link reference_item training_input
        access_session replay reconciliation order_event scoring_run""",
        "UPDATE": "stock job reconciliation decision",
        "UPDATE (active_version,next_version)": "shop",
        "INSERT": "stock catalog variant measurement issue reconciliation",
        "DELETE": "access_session replay reference_item history_link training_input scoring_run",
    },
    "snapshot": {
        "SELECT": "shop reconciliation order_event profile training_input experiment",
        "UPDATE": "reconciliation",
        "INSERT": "reconciliation",
    },
    "rollout": {
        "SELECT": "shop rollout experiment scoring_run",
        "UPDATE": "rollout experiment",
        "UPDATE (revision)": "shop",
        "INSERT": "rollout audit",
    },
    "finance": {"SELECT": "usage_day order_event"},
}


def grant(db, role: str, scope: str):
    status = db.execute(
        """SELECT rolsuper OR rolbypassrls OR rolcreaterole OR rolcreatedb OR rolname=current_user AS unsafe
        FROM pg_roles WHERE rolname=%s""",
        (role,),
    ).fetchone()
    if not status or status["unsafe"]:
        raise ValueError("use a dedicated unprivileged role")
    name = sql.Identifier(role)
    schema = sql.Identifier(db.execute("SELECT current_schema() AS name").fetchone()["name"])
    db.execute(sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(schema, name))
    for permissions, tables in ACCESS[scope].items():
        identifiers = sql.SQL(",").join(sql.Identifier(t) for t in tables.split())
        db.execute(
            sql.SQL("GRANT {} ON TABLE {} TO {}").format(sql.SQL(permissions), identifiers, name)
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("scope", choices=tuple(ACCESS))
    parser.add_argument("role")
    args = parser.parse_args()
    with connect(database_url(), row_factory=dict_row) as db:
        grant(db, args.role, args.scope)
