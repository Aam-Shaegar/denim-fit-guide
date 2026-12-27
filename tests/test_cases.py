import ast
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from fit.domain.fit import FitScore
from fit.service.cases import Recommend, select
from fit.service.ports import Actor, Conflict, Forbidden, Prediction, Snapshot
from fit.service.rollout import Release
from tests.test_fit import anna, jeans

SHOPPER = Actor("sample", "s_205", "v1", "shopper")


class Memory:
    def __init__(self):
        self.snap = Snapshot("c17", [jeans(375, "29"), jeans()])
        self.requests = {}
        self.reads = 0

    @contextmanager
    def transaction(self, actor, *, consistent=False, revoking=False):
        self.scope = (actor.shop, actor.session)
        yield SimpleNamespace(analysis=self, decisions=self, catalog=self, stock=self)

    def claim(self, key, digest):
        old, res = self.requests.setdefault((self.scope, key), (digest, None))
        if old != digest:
            raise Conflict("idempotency")
        return res

    def plan(self, running):
        return None

    def release(self):
        return Release("v1", "live", ["B"])

    def record_trial(self, decision_id, trial):
        self.trial = trial

    def capture(self, decision_id, features, scores):
        self.vectors = features
        self.scores = scores

    def hip_rating(self):
        return None

    def complete(self, key, result):
        self.requests[self.scope, key] = (self.requests[self.scope, key][0], result)

    def snapshot(self, style):
        self.reads += 1
        return self.snap

    def check(self, sku):
        return int(sku == jeans().sku)


class Reverse:
    def __init__(self, extra=False):
        self.extra = extra

    def score_batch(self, options, version):
        scores = [
            FitScore(x.sku, 0.89 if x.sku == jeans().sku else 0.65, 0.3) for x in reversed(options)
        ]
        if self.extra:
            scores.append(FitScore("unknown", 1, 0))
        return Prediction("v1", scores)


def test_batch():
    store = Memory()
    res = Recommend(store.transaction, {"sample": Reverse()}).execute(SHOPPER, "K", anna())
    assert res["selected_sku"] == jeans().sku
    res = Recommend(store.transaction, {"sample": Reverse(True)}).execute(SHOPPER, "K2", anna())
    assert (
        res["status"] == "compare"
        and res["model_version"] is None
        and res["fallback"] == "invalid_batch"
    )
    assert select(store.transaction, SHOPPER, jeans().sku)
    assert not select(store.transaction, SHOPPER, "missing")


def test_replay():
    m = Memory()
    use = Recommend(m.transaction)
    result = use.execute(SHOPPER, "K7", anna())
    m.snap = Snapshot("c18", [])
    assert result == use.execute(SHOPPER, "K7", anna()) and m.reads == 1
    with pytest.raises(Conflict):
        use.execute(SHOPPER, "K7", replace(anna(), preference="looser"))
    for actor in (replace(SHOPPER, shop="B"), replace(SHOPPER, session="s_206")):
        assert use.execute(actor, "K7", anna())["status"] == "abstain"
    with pytest.raises(Forbidden):
        use.execute(replace(SHOPPER, role="support"), "K7", anna())


def test_dependency_direction():
    restrictions = {
        "domain": {
            "fit.service",
            "fit.repository",
            "fit.adapters",
            "fit.transport",
            "fastapi",
            "psycopg",
            "boto3",
            "catboost",
        },
        "service": {
            "fit.repository",
            "fit.transport",
            "fit.adapters",
            "fastapi",
            "psycopg",
            "boto3",
            "catboost",
            "httpx",
        },
        "transport": {"fit.repository", "fit.adapters", "psycopg", "boto3", "catboost"},
        "repository": {"fit.transport", "fastapi", "catboost", "boto3"},
    }
    for layer, denied in restrictions.items():
        for path in (Path("fit") / layer).rglob("*.py"):
            for node in ast.walk(ast.parse(path.read_text())):
                if isinstance(node, ast.Import):
                    names = [x.name for x in node.names]
                elif isinstance(node, ast.ImportFrom):
                    assert node.level == 0, path
                    names = [node.module + "." + x.name for x in node.names]
                else:
                    continue
                assert not any(n == d or n.startswith(d + ".") for n in names for d in denied), path


def test_grid_limit_without_truncating_geometry():
    from fit.domain.features import MAX_CANDIDATES

    store = Memory()
    store.snap = Snapshot(
        "c18", [jeans(340, str(i + 40)) for i in range(MAX_CANDIDATES)] + [jeans()]
    )
    res = Recommend(store.transaction, {"sample": Reverse()}).execute(SHOPPER, "large", anna())
    assert res["fallback"] == "grid_limit" and res["method"] == "measurements"
    assert res["candidates"][0]["sku"] == jeans().sku


def test_shadow_uses_policy_without_displaying_proposed_size():
    class Shadow(Memory):
        def release(self):
            return Release("v1", "shadow", ["B"])

    class Close:
        def score_batch(self, options, version):
            scores = [
                FitScore(
                    option.sku,
                    0.81 if option.sku == jeans().sku else 0.79,
                    0.6 if option.sku == jeans().sku else 0.1,
                )
                for option in options
            ]
            return Prediction(version, scores)

    store = Shadow()
    result = Recommend(store.transaction, {"sample": Close()}).execute(SHOPPER, "shadow", anna())
    assert result["method"] == "measurements" and result["candidates"][0]["sku"] == jeans().sku
    assert "proposed_sku" not in result and result["selected_sku"] is None
    assert (
        store.trial.proposed_status == "recommend"
        and store.trial.proposed_sku == jeans(375, "29").sku
    )
    assert not store.trial.shown and store.trial.same_first is False
