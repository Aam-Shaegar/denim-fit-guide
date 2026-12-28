import os
from unittest.mock import patch

import psycopg

from fit.factory import merchants
from fit.transport.schema import Reference
from ops.dev import setup
from tools.benchmark import ORIGIN, distribution, garment, summarize


def test_tf10_boundaries():
    sample = [Reference(**garment(i)).garment() for i in range(1000)]
    assert len(set(sample)) == 1000
    assert distribution([]) is None
    data = [(i / 40, 300 if i < 950 else 300.001, 310, True, "recommend") for i in range(1000)]
    report = summarize(data, 0, 20)
    assert report["pass"] and report["fast_success"] == 950
    assert report["successful_server_ms"]["p95"] == 300
    assert not summarize(data, 0, 30)["pass"]
    for failure in ("timeout", "503", "model_offline", "abstain"):
        data[0] = (0, 0.5, 1.0, False, failure)
        report = summarize(data, 0, 20)
        assert (
            not report["pass"]
            and report["fast_success"] == 949
            and report["failed_or_fallback"] == 1
        )


def test_benchmark_prepares_a_catalog_without_office(schema_dsn, tmp_path):
    with patch.dict(os.environ, {"DATABASE_URL": schema_dsn}):
        os.environ.pop("TF_API", None)
        setup(tmp_path, ORIGIN)
        assert merchants()["sample"].office_origin is None
        with psycopg.connect(schema_dsn) as db:
            assert db.execute("SELECT origin FROM storefront").fetchall() == [(ORIGIN,)]
            assert db.execute("SELECT active_version FROM shop").fetchone() == ("c17",)
            assert db.execute("SELECT count(*) FROM assignment").fetchone() == (200,)
