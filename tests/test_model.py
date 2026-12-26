import json
from dataclasses import asdict, replace
from datetime import timedelta
from secrets import token_hex

import httpx
import pytest
from fastapi.testclient import TestClient

from fit.adapters.model import ModelClient
from fit.domain.features import SCHEMA, FeatureBuilder
from fit.domain.fit import FitPolicy
from fit.service.cases import Recommend
from fit.service.ports import Unavailable
from fit.service.rollout import Release
from ml.dataset import CUTS, dumps, read, split, synthetic
from ml.scoring import Bundle, file_digest
from ml.server import application
from ml.train import train
from ops.rollout import activate
from tests.conftest import PATH, RAW
from tests.test_cases import SHOPPER
from tests.test_fit import anna, jeans


@pytest.fixture(scope="session")
def trained(tmp_path_factory):
    path = tmp_path_factory.mktemp("models")
    data = synthetic(1800)
    report = train(data, CUTS, {"Z"}, path, "synthetic")
    return path, report


def test_chains_and_future(tmp_path):
    examples = synthetic(1300)
    before = split(examples, *CUTS, {"Z"})
    last = before["test"][-1]
    after = split(
        [
            replace(r, size_returns=1 - r.size_returns) if r is last and not r.unknown else r
            for r in examples
        ],
        *CUTS,
        {"Z"},
    )
    assert dumps(before["train"]) == dumps(after["train"])
    assert [r.features for r in before["test"]] == [r.features for r in after["test"]]
    groups = [{e.chain for e in before[p]} for p in ("train", "calibration", "test")]
    assert not (groups[0] & groups[1] or groups[1] & groups[2] or groups[0] & groups[2])
    assert not any(e.features.brand == "Z" for e in before["train"] + before["calibration"])
    crossing = replace(before["train"][0], mature=CUTS[0] + timedelta(days=1))
    assert split([crossing], *CUTS, {"Z"})["excluded"] == [crossing]
    path = tmp_path / "set.jsonl"
    path.write_bytes(dumps(examples))
    assert read(path) == examples


def test_model_training_and_server(trained, tmp_path):
    path, report = trained
    assert report["fit"]["log_loss"] < report["baseline"]["log_loss"]
    assert report["segments"]["held_brand"]["n"] and not report["screen_gate"]
    assert report["risk"]["n"] > 0
    key = token_hex(24)
    digest = file_digest(path / "release.json")
    with pytest.raises(ValueError):
        application(path, key, "bad")
    app = application(path, key, digest)
    row = FeatureBuilder().build(anna(), FitPolicy().compare(anna(), [jeans()])[0])
    body = {
        "version": report["version"],
        "policy": FitPolicy.version,
        "schema_id": SCHEMA,
        "items": [asdict(row)],
    }
    with TestClient(app) as c:
        headers = {"X-Model-Key": key}
        assert c.post("/score", headers=headers, json=body | {"version": "bad"}).status_code == 409
        assert c.post("/score", headers={"X-Model-Key": "bad"}, json=body).status_code == 403
        result = c.post("/score", headers=headers, json=body)
        assert result.status_code == 200, result.text
        assert result.json()["scores"] == [asdict(Bundle(path).score([row])[0])]
    for name in ("release.json", "fit.cbm", "risk.cbm"):
        (tmp_path / name).write_bytes((path / name).read_bytes())
    (tmp_path / "fit.cbm").write_bytes(b"synthetic-corruption")
    with pytest.raises(ValueError, match="digest"):
        Bundle(tmp_path)


def test_tf05_and_shadow(api, trained):
    path, report = trained
    dsn = api.db.pool.conninfo
    with pytest.raises(ValueError, match="quality gate"):
        activate(dsn, "sample", "shadow", ["B"], path, "production")
    with pytest.raises(ValueError, match="shadow observations"):
        activate(dsn, "sample", "canary", ["B"], path, "test")
    activate(dsn, "sample", "shadow", ["B"], path, "test")
    model = ModelClient("http://inference.invalid", token_hex(32))
    model.client.close()

    def serve(req):
        from fit.domain.features import Features

        features = [Features(**v) for v in json.loads(req.content)["items"]]
        return httpx.Response(
            200,
            json={
                "version": report["version"],
                "schema_id": SCHEMA,
                "policy": FitPolicy.version,
                "scores": [asdict(s) for s in Bundle(path).score(features)],
            },
        )

    model.client = httpx.Client(
        transport=httpx.MockTransport(serve), base_url="http://inference.invalid"
    )
    use = Recommend(api.db.transaction, {"sample": model})
    res = use.execute(SHOPPER, "first", anna())
    assert res["method"] == "measurements" and res["model_version"] is None
    activate(dsn, "sample", "canary", ["B"], path, "test")
    release = Release(report["version"], "canary", ["B"])
    visitors = [replace(SHOPPER, owner=f"p{i}", session=f"s{i}") for i in range(1000)]
    cohort = [v for v in visitors if release.show(v)]
    assert 20 < len(cohort) < 85
    assert use.execute(cohort[0], "included", anna())["model_version"] == report["version"]
    assert (
        use.execute(next(v for v in visitors if not release.show(v)), "out", anna())[
            "model_version"
        ]
        is None
    )
    model.client.close()

    def timeout(req):
        raise httpx.ReadTimeout("delayed")

    model.client = httpx.Client(
        transport=httpx.MockTransport(timeout), base_url="http://inference.invalid"
    )
    activate(dsn, "sample", "live", ["B"], path, "test")
    api.rec.scorers = {"sample": model}
    res = api.client.post(PATH, headers=api.headers, json=RAW).json()
    assert res["fallback"] == "timeout" and not res["model_version"] and res["status"] == "compare"
    assert res["candidates"][0]["waist_delta_cm"] == 0.5
    with api.db.pool.connection() as c:
        assert (
            c.execute("SELECT count(*) n FROM scoring_run WHERE failure='timeout'").fetchone()["n"]
            == 1
        )
    model.close()
    activate(dsn, "sample", "off", [], None, "test")
    assert use.execute(SHOPPER, "rollback", anna())["method"] == "measurements"


def test_invalid_response():
    model = ModelClient("http://inference.invalid", token_hex(24))
    model.client.close()
    model.client = httpx.Client(
        transport=httpx.MockTransport(lambda req: httpx.Response(409)),
        base_url="http://inference.invalid",
    )
    with pytest.raises(Unavailable, match="incompatible"):
        model.score_batch([], "v")
    model.close()


def test_tf05_socket(grid, trained):
    import time
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from threading import Thread

    class Slow(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            time.sleep(0.15)
            self.close_connection = True

    path, report = trained
    activate(grid.pool.conninfo, "sample", "live", ["B"], path, "test")
    with ThreadingHTTPServer(("127.0.0.1", 0), Slow) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        scorer = ModelClient(f"http://127.0.0.1:{server.server_port}", token_hex(24), 0.03)
        try:
            result = Recommend(grid.transaction, {"sample": scorer}).execute(
                SHOPPER, "slow", anna()
            )
            assert result["status"] == "compare" and result["fallback"] == "timeout"
            assert result["model_version"] is None
            assert [x["waist_delta_cm"] for x in result["candidates"]] == [0.5, -1.5]
        finally:
            scorer.close()
            server.shutdown()
            thread.join(2)


def test_artifact_roundtrip(files, trained, tmp_path):
    from ops.artifacts import download, upload

    path, report = trained
    upload(files, "sample", path)
    output = tmp_path / "model"
    with pytest.raises(ValueError):
        download(files, "sample", output, report["version"], "bad")
    download(files, "sample", output, report["version"], file_digest(path / "release.json"))
    assert Bundle(output).info == Bundle(path).info


def test_snapshot_consent_and_correction(api):
    from datetime import UTC, datetime

    from fit.domain.outcomes import OrderEvent
    from ml.dataset import snapshot
    from tests.conftest import WORKER
    from tests.test_orders import signed

    api.client.put(
        "/v1/profile/consent", headers=api.headers, json={"store": True, "training": True}
    ).raise_for_status()
    result = api.client.post(PATH, json=RAW, headers=api.headers).json()
    now = datetime.now(UTC)
    first = OrderEvent("e1", "l", "B410-30-32", "delivery", now, decision_id=result["decision_id"])
    signed(api, first).raise_for_status()
    signed(
        api, replace(first, event_id="e2", kind="feedback", ratings={"waist": "fits"})
    ).raise_for_status()
    signed(api, replace(first, event_id="e3", kind="return", reason="color")).raise_for_status()
    when = now + timedelta(days=18)
    earlier = snapshot(api.db.transaction, WORKER, when)
    assert len(earlier) == 1 and earlier[0].features.delta == {"waist": 5, "inseam": 0}
    assert earlier[0].ratings == {"waist": "fits"} and not earlier[0].size_returns
    signed(
        api,
        replace(
            first,
            event_id="fix",
            kind="correct",
            occurred_at=when + timedelta(days=1),
            reason="size",
            corrects="e3",
        ),
    ).raise_for_status()
    assert snapshot(api.db.transaction, WORKER, when) == earlier
    later = snapshot(api.db.transaction, WORKER, when + timedelta(days=2))
    assert later[0].features == earlier[0].features and later[0].size_returns == 1
    api.client.delete("/v1/profile", headers=api.headers).raise_for_status()
    assert not snapshot(api.db.transaction, WORKER, when + timedelta(days=2))
