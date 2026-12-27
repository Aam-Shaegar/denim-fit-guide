import hmac
from collections import defaultdict
from math import ceil, sqrt
from statistics import NormalDist, mean, variance

from fit.domain.outcomes import Outcome


def group(salt: str, owner: str) -> tuple[str, str]:
    key = hmac.digest(salt.encode(), owner.encode(), "sha256")
    return key.hex(), "widget" if key[0] < 128 else "control"


def sample_size(sd: float, effect: float) -> int:
    if min(sd, effect) <= 0:
        raise ValueError("positive margin spread and effect required")
    z = NormalDist().inv_cdf
    return max(2, ceil(2 * ((z(0.975) + z(0.8)) * sd / effect) ** 2))


def wilson(positive: int, n: int):
    if not n:
        return [0, 1]
    z = NormalDist().inv_cdf(0.975)
    p = positive / n
    center = (p + z * z / (2 * n)) / (1 + z * z / n)
    span = z * sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return [max(0, center - span), min(1, center + span)]


def rate(numerator, denominator):
    return numerator / denominator if denominator else None


def batches(outcomes: list[Outcome], catalog: dict[str, dict]):
    rows = defaultdict(list)
    for o in outcomes:
        item = catalog.get(o.line_id)
        if item:
            rows[item["brand"], item["style_id"], item["batch"]].append(o)
    result = []
    for (brand, style, batch), items in sorted(rows.items()):
        total = sum(r.delivered for r in items)
        returns = sum(r.size_returns for r in items)
        result.append(
            {
                "brand": brand,
                "style": style,
                "batch": batch,
                "delivered": total,
                "size_returns": returns,
                "rate": rate(returns, total),
                "ci": wilson(returns, total),
                "unknown": sum(r.unknown for r in items),
            }
        )
    overall = sum(r["size_returns"] for r in result)
    base = sum(r["delivered"] for r in result)
    for row in result:
        other = rate(overall - row["size_returns"], base - row["delivered"])
        row["alert"] = other is not None and row["ci"][0] > other
    return result


def economic_report(
    plan: dict,
    visitors: list[dict],
    lines: dict[str, dict],
    mature: list[Outcome],
    cancelled: set[str],
    current: bool,
):
    by_id = {r.line_id: r for r in mature}
    by_visit = defaultdict(list)
    pending = 0
    for line, meta in lines.items():
        if line in by_id:
            by_visit[meta["visit_id"]].append(by_id[line])
        elif line not in cancelled:
            pending += 1
    arms = {}
    profits = {}
    for arm in ("control", "widget"):
        users = [r for r in visitors if r["arm"] == arm]
        complete = [o for u in users for o in by_visit[u["visit_id"]]]
        costs = plan["cost_kopecks"] if arm == "widget" else 0
        values = [(int(u["margin"]) - costs) / 100 for u in users]
        profits[arm] = values
        total = sum(r.delivered for r in complete)
        returns = sum(r.size_returns for r in complete)
        unknown = sum(r.unknown for r in complete)
        all_returns = sum(sum(r.reasons.values()) for r in complete)
        size = rate(returns, total)
        arms[arm] = {
            "visitors": len(users),
            "opened": sum(u["opened"] for u in users),
            "converted": sum(u["converted"] for u in users),
            "conversion": rate(sum(u["converted"] for u in users), len(users)),
            "margin": round(sum(values), 2),
            "profit_per_visitor": mean(values) if users else None,
            "size_rate": size,
            "size_ci": wilson(returns, total),
            "delivered": total,
            "unknown_rate": rate(unknown, all_returns),
            "multiple": sum(r.multiple for r in complete),
        }
    widget, control = arms["widget"], arms["control"]
    reasons = []
    gain = ci = None
    if plan["state"] != "closed":
        reasons.append("window")
    if not current:
        reasons.append("delayed")
    if pending:
        reasons.append("pending")
    if any((v["unknown_rate"] or 0) > 0.1 for v in arms.values()):
        reasons.append("reasons")
    if any(v["visitors"] < plan["required_per_arm"] for v in arms.values()):
        reasons.append("volume")
    if all(profits.values()):
        gain = widget["profit_per_visitor"] - control["profit_per_visitor"]
        if min(map(len, profits.values())) >= 2:
            span = NormalDist().inv_cdf(0.975) * sqrt(
                sum(variance(v) / len(v) for v in profits.values())
            )
            ci = [gain - span, gain + span]
        if widget["conversion"] < control["conversion"] - plan["conversion_guard"]:
            reasons.append("conversion")
    if not ci or ci[0] <= 0:
        reasons.append("profit")
    if (
        not all(v["delivered"] for v in arms.values())
        or widget["size_ci"][0] > control["size_ci"][1]
    ):
        reasons.append("size")
    return {
        "code": plan["code"],
        "state": plan["state"],
        "versions": {k: plan[k + "_version"] for k in ("catalog", "model", "policy")},
        "arms": arms,
        "gain": gain,
        "ci": ci,
        "plan": plan["required_per_arm"],
        "pending": pending,
        "preliminary": bool(set(reasons) & {"pending", "window", "delayed", "reasons"}),
        "holds": reasons,
        "eligible_for_review": not reasons,
    }
