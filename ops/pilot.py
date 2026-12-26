from datetime import UTC, datetime, timedelta

from fit.domain.experiment import group, sample_size
from fit.domain.fit import FitPolicy
from fit.domain.outcomes import OrderEvent
from fit.repository.pg import Database
from fit.service.ports import Actor


def prepare(db: Database):
    now = datetime.now(UTC)
    day = now - timedelta(days=45)
    shop = "sample"
    code = "pilot-example"
    salt = "frozen-synthetic-cohort"
    actor = Actor(shop, "lab", "example", "worker")
    with db.transaction(actor) as tx:
        if tx.analysis.plan():
            return
        tx.analysis.start(code, salt, sample_size(300, 40), 0.01, 0, FitPolicy.version)
        counts = {"widget": 0, "control": 0}
        for i in range(1000):
            visitor, arm = group(salt, f"synthetic-{i}")
            if counts[arm] == 100:
                continue
            n = counts[arm]
            counts[arm] += 1
            assignment = tx.analysis.assign(code, visitor, arm)
            if n < 40:
                if arm == "widget":
                    tx.analysis.opened(code, visitor)
                line = f"example-{i}"
                sku = "B410-30-32" if arm == "widget" else "B410-29-32"
                kinds = ["purchase", "delivery"]
                if n < (4 if arm == "widget" else 6):
                    kinds.append("return")
                for step, kind in enumerate(kinds):
                    margin = 0
                    if kind == "delivery":
                        margin = 30000 if arm == "widget" else 25000
                    tx.events.record(
                        OrderEvent(
                            f"{line}-{kind}",
                            line,
                            sku,
                            kind,
                            day + timedelta(days=step),
                            order_id=line,
                            style_id="B-410-blue",
                            visit_id=assignment["visit_id"],
                            margin_kopecks=margin,
                            reason="size" if kind == "return" else None,
                        )
                    )
            if min(counts.values()) == 100:
                break
        if sum(counts.values()) != 200:
            raise RuntimeError("cohort")
        tx.analysis.stop(code)
        tx.events.reconcile((day + timedelta(days=1)).date().isoformat(), 80, True)
        tx.events.reconcile((now.date() - timedelta(days=1)).isoformat(), 0, True)
    with db.pool.connection() as conn:
        conn.execute(
            """UPDATE experiment SET started=%s,stopped=%s WHERE shop=%s AND code=%s""",
            (day - timedelta(days=1), day + timedelta(days=3), shop, code),
        )
        conn.execute(
            """UPDATE assignment SET assigned_at=%s,
            opened_at=CASE WHEN opened_at IS NOT NULL THEN %s END WHERE shop=%s AND code=%s""",
            (day - timedelta(hours=2), day - timedelta(hours=1), shop, code),
        )
