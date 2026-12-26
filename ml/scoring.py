import hashlib
import json
from pathlib import Path

import numpy as np
from catboost import CatBoostClassifier

from fit.domain.features import SCHEMA, Features
from fit.domain.fit import FitPolicy, FitScore

LABELS = ("tight", "fits", "loose")


def file_digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def prior(feature: Features, stats: dict) -> float:
    return stats["styles"].get(feature.style, stats["brands"].get(feature.brand, stats["category"]))


def softmax(logits, temperature: float = 1):
    values = np.asarray(logits, dtype=float) / temperature
    exp = np.exp(values - values.max(axis=1, keepdims=True))
    return exp / exp.sum(axis=1, keepdims=True)


def raw(model, x):
    logits = np.asarray(model.predict(x, prediction_type="RawFormulaVal", thread_count=1))
    if logits.ndim == 1:
        return np.column_stack((np.zeros(len(logits)), logits))
    return logits


class Bundle:
    def __init__(self, path: Path):
        self.info = json.loads((path / "release.json").read_text())
        if (
            self.info["schema"] != SCHEMA
            or self.info["policy"] != FitPolicy.version
            or self.info["category"] != "jeans"
        ):
            raise ValueError("incompatible bundle")
        self.models = {}
        for name in ("fit", "risk"):
            file = path / (name + ".cbm")
            if file_digest(file) != self.info["hashes"][name]:
                raise ValueError("model digest")
            self.models[name] = CatBoostClassifier().load_model(str(file))

    def predict(self, rows: list[Features]) -> tuple[np.ndarray, np.ndarray]:
        if not rows or len(rows) > 200:
            raise ValueError("batch")
        stats = self.info["priors"]
        fit = [f.by_zone(z, prior(f, stats)) for f in rows for z in f.delta]
        risk = [f.inputs(prior(f, stats)) for f in rows]
        temp = self.info["temperature"]
        return (
            softmax(raw(self.models["fit"], fit), temp["fit"]),
            softmax(raw(self.models["risk"], risk), temp["risk"])[:, 1],
        )

    def score(self, rows: list[Features]) -> list[FitScore]:
        probs, risk = self.predict(rows)
        result = []
        offset = 0
        for f, r in zip(rows, risk, strict=True):
            block = probs[offset : offset + len(f.delta), 1]
            score = float(np.exp(np.log(np.maximum(block, 1e-12)).mean()))
            result.append(FitScore(f.sku, score, float(r)))
            offset += len(f.delta)
        return result
