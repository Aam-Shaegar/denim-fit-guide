import argparse
import hashlib
import json
import os
import platform
import subprocess
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from time import perf_counter

import catboost
import numpy as np
from catboost import CatBoostClassifier

from fit.domain.features import SCHEMA
from fit.domain.fit import FitPolicy
from ml.dataset import CUTS, Example, dumps, read, split, synthetic
from ml.scoring import LABELS, Bundle, file_digest, prior, raw, softmax


def priors(rows: list[Example]):
    category = [0, 0]
    brands = defaultdict(lambda: [0, 0])
    styles = defaultdict(lambda: [0, 0])
    owner = {}
    for row in rows:
        f = row.features
        owner[f.style] = f.brand
        for target in (category, brands[f.brand], styles[f.style]):
            target[0] += row.size_returns
            target[1] += row.delivered - row.unknown
    avg = (category[0] + 1) / (category[1] + 2)
    brand = {k: (r + 20 * avg) / (d + 20) for k, (r, d) in brands.items()}
    return {
        "category": avg,
        "brands": brand,
        "styles": {k: (r + 30 * brand[owner[k]]) / (d + 30) for k, (r, d) in styles.items()},
    }


def arrays(rows: list[Example], stats: dict):
    x, y, zones, refs, base = [], [], [], [], []
    risk_x, risk_y = [], []
    for row in rows:
        f = row.features
        p = prior(f, stats)
        for zone, label in row.ratings.items():
            if zone not in f.delta:
                continue
            x.append(f.by_zone(zone, p))
            y.append(LABELS.index(label))
            zones.append(zone)
            refs.append(row)
            d = f.adjusted(zone)
            t = f.tolerance[zone]
            base.append([(-d - t) / 10, 0.8 - max(0, abs(d) - t) / 10, (d - t) / 10])
        for i in range(row.delivered - row.unknown):
            risk_x.append(f.inputs(p))
            risk_y.append(int(i < row.size_returns))
    return {
        "fit": (x, np.array(y)),
        "risk": (risk_x, np.array(risk_y)),
        "baseline": np.array(base),
        "examples": refs,
        "zones": zones,
    }


def losses(probs, y):
    return -np.log(np.clip(probs[np.arange(len(y)), y], 1e-12, 1))


def calibrate(logits, y):
    return float(min(np.geomspace(0.25, 4, 91), key=lambda t: losses(softmax(logits, t), y).mean()))


def metrics(probs, y):
    confidence = probs.max(axis=1)
    right = probs.argmax(axis=1) == y
    bins = np.minimum(9, (confidence * 10).astype(int))
    ece = sum(
        abs(float((confidence[bins == b] - right[bins == b]).sum())) for b in range(10)
    ) / len(y)
    return {
        "n": len(y),
        "log_loss": float(losses(probs, y).mean()),
        "ece": ece,
        "accuracy": float(right.mean()),
        "confident_error": float((~right & (confidence >= 0.9)).mean()),
    }


def interval(values, refs, seed=410):
    groups = defaultdict(list)
    for value, row in zip(values, refs, strict=True):
        groups[row.chain].append(value)
    totals = np.array([(sum(g), len(g)) for g in groups.values()])
    rng = np.random.default_rng(seed)
    sums = totals[rng.integers(len(totals), size=(400, len(totals)))].sum(axis=1)
    return [float(x) for x in np.quantile(sums[:, 0] / sums[:, 1], [0.025, 0.975])]


def evaluation(matrix, models, temperature, holdout):
    x, y = matrix["fit"]
    rx, ry = matrix["risk"]
    baseline = softmax(matrix["baseline"], temperature["baseline"])
    fit = softmax(raw(models["fit"], x), temperature["fit"])
    risk = softmax(raw(models["risk"], rx), temperature["risk"])
    examples = matrix["examples"]
    segments = {
        "held_brand": [e.features.brand in holdout for e in examples],
        "new_customer": [e.new_customer for e in examples],
        "rare": [e.features.size in {"W26", "W38", "W39"} for e in examples],
        "collection": [e.features.style.endswith("-fresh") for e in examples],
        "multiple": [e.multiple for e in examples],
        "adjacent": [e.fitting for e in examples],
        "small": [
            int(e.features.size[1:]) < 30
            if e.features.size.startswith("W") and e.features.size[1:].isdigit()
            else False
            for e in examples
        ],
    }
    for z in set(matrix["zones"]):
        segments[z] = [x == z for x in matrix["zones"]]
    report = {}
    for name, mask in sorted(segments.items()):
        if not any(mask):
            report[name] = {"n": 0}
            continue
        subset = [row for row, m in zip(examples, mask, strict=True) if m]
        report[name] = metrics(fit[mask], y[mask]) | {
            "loss_ci": interval(losses(fit[mask], y[mask]), subset)
        }
    return {
        "fit": metrics(fit, y),
        "baseline": metrics(baseline, y),
        "fit_loss_ci": interval(losses(fit, y), examples),
        "risk": metrics(risk, ry),
        "segments": report,
        "relative_gain": float(1 - losses(fit, y).mean() / losses(baseline, y).mean()),
    }


def train(rows: list[Example], cuts: tuple, holdout: set[str], out: Path, source: str, seed=410):
    start = perf_counter()
    parts = split(rows, *cuts, holdout)
    ordered = sorted(parts["train"], key=lambda r: r.when)
    if len(ordered) < 100:
        raise ValueError("insufficient training period")
    prior_end = ordered[len(ordered) // 5].when
    stats = priors([x for x in ordered if x.mature < prior_end])
    train_rows = [x for x in ordered if x.when >= prior_end]
    tr, cal, test = (
        arrays(items, stats) for items in (train_rows, parts["calibration"], parts["test"])
    )
    options = dict(
        iterations=100,
        depth=5,
        learning_rate=0.13,
        random_seed=seed,
        thread_count=1,
        allow_writing_files=False,
        verbose=False,
        task_type="CPU",
    )
    models = {}
    temperatures = {}
    for k, loss in (("fit", "MultiClass"), ("risk", "Logloss")):
        x, y = tr[k]
        classes = 3 if k == "fit" else 2
        if set(y) != set(range(classes)) or any(len(m[k][1]) < 20 for m in (cal, test)):
            raise ValueError("missing classes or control examples")
        model = CatBoostClassifier(loss_function=loss, **options)
        model.fit(x, y)
        models[k] = model
        cx, cy = cal[k]
        temperatures[k] = calibrate(raw(model, cx), cy)
    temperatures["baseline"] = calibrate(cal["baseline"], cal["fit"][1])
    results = evaluation(test, models, temperatures, holdout)
    checksum = hashlib.sha256(dumps(rows)).hexdigest()
    code = (
        os.getenv("TF_CODE_VERSION")
        or subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    )
    version = hashlib.sha256(
        json.dumps(
            [checksum, code, options, [str(c) for c in cuts], sorted(holdout), source],
            sort_keys=True,
        ).encode()
    ).hexdigest()[:16]
    out.mkdir(parents=True, exist_ok=True)
    for name, model in models.items():
        model.save_model(str(out / (name + ".cbm")))
    manifest = {
        "version": version,
        "source": source,
        "code": code,
        "training_code_sha256": hashlib.sha256(
            b"".join(
                p.read_bytes()
                for p in sorted([*Path("ml").glob("*.py"), *Path("fit/domain").glob("*.py")])
            )
        ).hexdigest(),
        "schema": SCHEMA,
        "policy": FitPolicy.version,
        "category": "jeans",
        "parameters": options,
        "data_sha256": checksum,
        "temperature": temperatures,
        "priors": stats,
        "hashes": {k: file_digest(out / (k + ".cbm")) for k in models},
        "holdout": sorted(holdout),
        "cuts": [x.isoformat() for x in cuts],
        "prior_end": prior_end.isoformat(),
        "counts": {k: len(v) for k, v in parts.items()},
        "runtime": {
            "python": platform.python_version(),
            "numpy": np.__version__,
            "catboost": catboost.__version__,
            "machine": platform.machine(),
        },
    }
    (out / "release.json").write_text(json.dumps(manifest, sort_keys=True, indent=2))
    bundle = Bundle(out)
    for k in models:
        x = test[k][0][:50]
        np.testing.assert_allclose(raw(models[k], x), raw(bundle.models[k], x), atol=1e-10)
    eligible = parts["test"]
    scores = []
    for i in range(0, len(eligible), 100):
        scores.extend(bundle.score([r.features for r in eligible[i : i + 100]]))
    requests = defaultdict(list)
    for row, score in zip(eligible, scores, strict=True):
        if len(row.features.delta) == 4:
            requests[row.chain, row.when].append((row, score))
    results["candidate_fraction"] = float(np.mean([s.fit >= FitPolicy.min_fit for s in scores]))
    results["requests"] = len(requests)
    results["coverage"] = sum(
        max(s.fit for _, s in group) >= FitPolicy.min_fit for group in requests.values()
    ) / max(1, len(requests))
    wins = []
    for group in requests.values():
        if len(group) < 2 or not all(row.fitting and row.ratings for row, _ in group):
            continue
        outcomes = [
            sum(label == "fits" for label in row.ratings.values()) / len(row.ratings)
            for row, _ in group
        ]
        if max(outcomes) == min(outcomes):
            continue
        chosen = max(range(len(group)), key=lambda i: group[i][1].fit)
        wins.append(outcomes[chosen] == max(outcomes))
    results["adjacent_ranking"] = {
        "pairs": len(wins),
        "accuracy": sum(wins) / len(wins) if wins else None,
    }
    results["unknown_bounds"] = [
        sum(x.size_returns + unknown * x.unknown for x in eligible)
        / sum(x.delivered for x in eligible)
        for unknown in (0, 1)
    ]
    results["screen_gate"] = bool(
        results["relative_gain"] >= 0.05
        and results["fit"]["ece"] <= 0.05
        and results["coverage"] >= 0.6
        and results["requests"] >= 200
        and source == "partner"
    )
    results["seconds"] = perf_counter() - start
    results["version"] = version
    results["source"] = source
    (out / "metrics.json").write_text(json.dumps(results, sort_keys=True, indent=2))
    return results


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--input", type=Path)
    parser.add_argument("--cuts", nargs=3, type=datetime.fromisoformat)
    parser.add_argument("--holdout", nargs="+")
    parser.add_argument("--count", type=int, default=6000)
    args = parser.parse_args()
    if args.input:
        if not args.cuts or not args.holdout:
            parser.error("provide cuts and held brands")
        result = train(read(args.input), tuple(args.cuts), set(args.holdout), args.out, "partner")
    else:
        result = train(synthetic(args.count), CUTS, {"Z"}, args.out, "synthetic")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
