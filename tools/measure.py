import csv
import json
import statistics
import sys
from pathlib import Path


def audit(rows: list[dict[str, str]]) -> dict:
    zones = ("waist_mm", "inseam_mm", "hip_mm", "rise_mm")
    operators = {row["operator"] for row in rows}
    pairs = {row["pair"] for row in rows}
    indexed = {(r["operator"], r["pair"]): r for r in rows}
    if (
        not all(operators | pairs)
        or len(operators) != 2
        or len(pairs) < 30
        or len(indexed) != len(rows)
        or len(rows) != 2 * len(pairs)
    ):
        raise ValueError("two independent measurements for at least 30 pairs required")
    result = {}
    a, b = sorted(operators)
    for zone in zones:
        if any(not 0 < int(row[zone]) <= 2000 for row in rows):
            raise ValueError(zone)
        gap = [abs(int(indexed[a, p][zone]) - int(indexed[b, p][zone])) for p in pairs]
        result[zone] = {
            "median": statistics.median(gap),
            "p95": statistics.quantiles(gap, n=20, method="inclusive")[-1],
            "max": max(gap),
            "over_5": sum(x > 5 for x in gap),
        }
    return {"pairs": len(pairs), "zones": result}


if __name__ == "__main__":
    with Path(sys.argv[1]).open(encoding="utf-8-sig", newline="") as source:
        print(json.dumps(audit(list(csv.DictReader(source))), indent=2))
