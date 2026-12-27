import argparse
import hashlib
import json
import os
import platform
import re
import subprocess
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter, process_time

import catboost
import numpy as np
from catboost import CatBoostClassifier

from fit.adapters.artifacts import FILES, verify_bundle
from fit.domain.features import MAX_CANDIDATES, SCHEMA
from fit.domain.fit import FitPolicy, Zone
from fit.service.rollout import match_scores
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
        for z in Zone:
            zone = z.value
            if zone not in row.ratings or zone not in f.delta:
                continue
            label = row.ratings[zone]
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
    sums = np.array(
        [totals[rng.integers(len(totals), size=len(totals))].sum(axis=0) for _ in range(400)]
    )
    return [float(x) for x in np.quantile(sums[:, 0] / sums[:, 1], [0.025, 0.975])]


def marked_waist(size: str):
    match = re.fullmatch(r"W([0-9]+)(?:/L[0-9]+)?", size)
    return int(match[1]) if match else None


def evaluation(matrix, models, temperature, holdout, training):
    x, y = matrix["fit"]
    rx, ry = matrix["risk"]
    baseline = softmax(matrix["baseline"], temperature["baseline"])
    fit = softmax(raw(models["fit"], x), temperature["fit"])
    risk = softmax(raw(models["risk"], rx), temperature["risk"])
    examples = matrix["examples"]
    counts = Counter(x.features.size for x in training)
    marks = [marked_waist(e.features.size) for e in examples]
    segments = {
        "held_brand": [e.features.brand in holdout for e in examples],
        "new_customer": [e.new_customer is True for e in examples],
        "rare": [counts[e.features.size] < 100 for e in examples],
        "collection": [e.collection is True for e in examples],
        "multiple": [e.multiple for e in examples],
        "adjacent": [e.fitting for e in examples],
        "small": [n is not None and n < 30 for n in marks],
        "regular": [n is not None and 30 <= n < 34 for n in marks],
        "large": [n is not None and n >= 34 for n in marks],
    }
    for brand in {e.features.brand for e in examples}:
        segments["brand/" + brand] = [e.features.brand == brand for e in examples]
    for z in set(matrix["zones"]):
        segments[z] = [x == z for x in matrix["zones"]]
    report = {}
    for name, mask in sorted(segments.items()):
        if not any(mask):
            report[name] = {"n": 0}
            continue
        subset = [row for row, m in zip(examples, mask, strict=True) if m]
        report[name] = metrics(fit[mask], y[mask]) | {
            "loss_ci": interval(losses(fit[mask], y[mask]), subset),
            "baseline_log_loss": float(losses(baseline[mask], y[mask]).mean()),
        }
    return {
        "fit": metrics(fit, y),
        "baseline": metrics(baseline, y),
        "fit_loss_ci": interval(losses(fit, y), examples),
        "risk": metrics(risk, ry),
        "segments": report,
        "relative_gain": float(1 - losses(fit, y).mean() / losses(baseline, y).mean()),
    }


def grid_decision(choices, scores):
    items = list(choices)
    ranked, tied = FitPolicy.shortlist(items, match_scores(items, scores))
    return ranked[0].sku if ranked and not tied else None


def full_coverage(bundle, requests):
    flat = [feature for batch in requests.values() for feature in batch]
    scores = []
    for i in range(0, len(flat), MAX_CANDIDATES):
        scores.extend(bundle.score(flat[i : i + MAX_CANDIDATES]))
    offset = 0
    by_brand = defaultdict(list)
    for choices in requests.values():
        group = scores[offset : offset + len(choices)]
        offset += len(choices)
        by_brand[choices[0].brand].append(grid_decision(choices, group) is not None)
    answered = sum(sum(x) for x in by_brand.values())
    return {
        "requests": len(requests),
        "answered": answered,
        "coverage": answered / max(1, len(requests)),
        "brand_coverage": {
            k: {"requests": len(v), "coverage": sum(v) / len(v)}
            for k, v in sorted(by_brand.items())
        },
    }


def paired_ranking(groups):
    pairs = 0
    wins = []
    for group in groups:
        if len(group) < 2 or not all(row.fitting for row, _ in group):
            continue
        choices = [row.features for row, _ in group]
        if len({f.sku for f in choices}) != len(choices):
            continue
        common = set.intersection(*(set(r.ratings) & r.features.delta.keys() for r, _ in group))
        if not common:
            continue
        outcomes = {
            row.features.sku: sum(row.ratings[z] == "fits" for z in common) for row, _ in group
        }
        if len(set(outcomes.values())) < 2:
            continue
        pairs += 1
        chosen = grid_decision(choices, [score for _, score in group])
        if chosen:
            wins.append(outcomes[chosen] == max(outcomes.values()))
    return {
        "pairs": pairs,
        "answered": len(wins),
        "accuracy": sum(wins) / len(wins) if wins else None,
    }


def train(rows: list[Example], cuts: tuple, holdout: set[str], out: Path, source: str, seed=410):
    if source not in ("partner", "synthetic") or (
        source == "partner" and any(r.synthetic_source for r in rows)
    ):
        raise ValueError("dataset provenance")
    out.mkdir(parents=True, exist_ok=True, mode=0o700)
    if any((out / name).exists() or (out / name).is_symlink() for name in FILES):
        raise FileExistsError("choose a new model directory")
    code = os.getenv("TF_CODE_VERSION")
    if not code and Path(".git").exists():
        code = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    if not code or not re.fullmatch(r"[0-9a-f]{40}", code):
        raise ValueError("set TF_CODE_VERSION to the complete Git revision")
    with TemporaryDirectory(dir=out) as name:
        stage = Path(name)
        results = _build_candidate(rows, cuts, holdout, stage, source, seed, code)
        verify_bundle({file: (stage / file).read_bytes() for file in FILES})
        for file in FILES:
            os.link(stage / file, out / file)
        return results


def _build_candidate(
    rows: list[Example],
    cuts: tuple,
    holdout: set[str],
    out: Path,
    source: str,
    seed: int,
    code: str,
):
    start = perf_counter()
    cpu = process_time()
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
    results = evaluation(test, models, temperatures, holdout, parts["train"])
    checksum = hashlib.sha256(dumps(rows)).hexdigest()
    training_hash = hashlib.sha256(
        b"".join(
            p.read_bytes()
            for p in sorted([*Path("ml").glob("*.py"), *Path("fit/domain").glob("*.py")])
        )
    ).hexdigest()
    version = hashlib.sha256(
        json.dumps(
            [
                checksum,
                code,
                training_hash,
                options,
                [str(c) for c in cuts],
                sorted(holdout),
                source,
            ],
            sort_keys=True,
        ).encode()
    ).hexdigest()[:16]
    for name, model in models.items():
        model.save_model(str(out / (name + ".cbm")))
    manifest = {
        "version": version,
        "source": source,
        "code": code,
        "training_code_sha256": training_hash,
        "lock_sha256": file_digest(Path("uv.lock")),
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
            "system": platform.system(),
            "cores": os.cpu_count(),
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
            requests[row.request or (row.chain, row.when)].append((row, score))
    results["candidate_fraction"] = float(np.mean([s.fit >= FitPolicy.min_fit for s in scores]))
    results["observed_only_coverage"] = sum(
        max(s.fit for _, s in group) >= FitPolicy.min_fit for group in requests.values()
    ) / max(1, len(requests))
    results["observed_groups"] = len(requests)
    complete = {}
    for row in eligible:
        if row.request and row.candidates and all(len(f.delta) == 4 for f in row.candidates):
            complete[row.request] = row.candidates
    results.update(full_coverage(bundle, complete))
    results["adjacent_ranking"] = paired_ranking(requests.values())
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
    results["qualified_brands"] = [
        brand
        for brand, coverage in results["brand_coverage"].items()
        if results["screen_gate"]
        and coverage["requests"] >= 200
        and coverage["coverage"] >= 0.6
        and (segment := results["segments"].get("brand/" + brand))
        and segment["n"] >= 200
        and segment["ece"] <= 0.05
        and segment["log_loss"] <= 0.95 * segment["baseline_log_loss"]
    ]
    results["cpu_seconds"] = process_time() - cpu
    results["seconds"] = perf_counter() - start
    results["version"] = version
    results["source"] = source
    (out / "metrics.json").write_text(json.dumps(results, sort_keys=True, indent=2))
    manifest["metrics_sha256"] = file_digest(out / "metrics.json")
    (out / "release.json").write_text(json.dumps(manifest, sort_keys=True, indent=2))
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
        if not args.cuts or not args.holdout or any(x.tzinfo is None for x in args.cuts):
            parser.error("provide cuts and held brands")
        result = train(read(args.input), tuple(args.cuts), set(args.holdout), args.out, "partner")
    else:
        result = train(synthetic(args.count), CUTS, {"Z"}, args.out, "synthetic")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
