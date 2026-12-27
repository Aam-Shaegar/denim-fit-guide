import argparse
import hashlib
import json
import os
from pathlib import Path

from psycopg import connect
from psycopg.rows import dict_row

from fit.adapters.artifacts import verify_report
from fit.domain.features import SCHEMA
from fit.domain.fit import FitPolicy
from fit.settings import database_url


def activate(dsn: str, shop: str, mode: str, brands: list[str], path: Path | None, stage: str):
    if mode not in {"live", "canary", "off", "shadow"}:
        raise ValueError("mode")
    if mode != "off":
        if not path or not brands:
            raise ValueError("manifest and brands required")
        manifest = (path / "release.json").read_bytes()
        report = (path / "metrics.json").read_bytes()
        info, metrics = verify_report(manifest, report)
        version = info["version"]
        if (info["policy"], info["schema"], info["category"]) != (
            FitPolicy.version,
            SCHEMA,
            "jeans",
        ):
            raise ValueError("bundle mismatch")
        if stage not in {"development", "test"}:
            if info["source"] != "partner" or (mode != "shadow" and not metrics["screen_gate"]):
                raise ValueError("quality gate")
            if mode == "canary" and not set(brands) <= set(metrics.get("qualified_brands", [])):
                raise ValueError("brand gate")
            if mode == "live":
                raise ValueError("pilot is limited to five percent")
            approvals = json.loads(Path(os.environ["TF_APPROVALS_FILE"]).read_text())[shop]
            if (
                approvals["manifest"] != hashlib.sha256(manifest).hexdigest()
                or approvals["metrics"] != hashlib.sha256(report).hexdigest()
                or not set(brands) <= set(approvals["brands"])
            ):
                raise ValueError("approval")
    with connect(dsn, row_factory=dict_row) as db:
        db.execute("SELECT set_config('app.shop',%s,true)", (shop,))
        if not db.execute(
            "SELECT shop FROM shop WHERE shop=%s AND (NOT suspended OR %s) FOR UPDATE",
            (shop, mode == "off"),
        ).fetchone():
            raise ValueError("shop")
        if db.execute(
            "SELECT 1 FROM experiment WHERE shop=%s AND state='running'", (shop,)
        ).fetchone():
            if mode != "off":
                raise ValueError("experiment frozen")
            db.execute(
                "UPDATE experiment SET state='interrupted',stopped=now() WHERE shop=%s AND state='running'",
                (shop,),
            )
        if mode == "canary":
            observed = db.execute(
                """SELECT DISTINCT brand FROM scoring_run WHERE shop=%s AND version=%s
                AND mode='shadow' AND failure IS NULL""",
                (shop, version),
            ).fetchall()
            if not set(brands) <= {row["brand"] for row in observed}:
                raise ValueError("require shadow observations")
        previous = db.execute(
            """UPDATE rollout SET mode='off',changed_at=now() WHERE shop=%s AND mode!='off' RETURNING version""",
            (shop,),
        ).fetchone()
        if mode != "off":
            db.execute(
                """INSERT INTO rollout(shop,version,mode,brands) VALUES(%s,%s,%s,%s)
                 ON CONFLICT(shop,version) DO UPDATE SET mode=excluded.mode,brands=excluded.brands,changed_at=now()""",
                (shop, version, mode, brands),
            )
        target = (
            (previous["version"] if previous else "off")
            + "->"
            + (version if mode != "off" else "off")
        )
        db.execute(
            "INSERT INTO audit(shop,operator,action,target) VALUES(%s,current_user,%s,%s)",
            (shop, "model_" + mode, target),
        )
        return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("shop")
    parser.add_argument("mode", choices=["live", "canary", "off", "shadow"])
    parser.add_argument("--brands", nargs="+", default=[])
    parser.add_argument("--path", type=Path)
    args = parser.parse_args()
    print(
        activate(
            database_url(),
            args.shop,
            args.mode,
            args.brands,
            args.path,
            os.getenv("TF_ENV", "production"),
        )
    )
