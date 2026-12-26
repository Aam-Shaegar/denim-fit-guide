from fit.transport.schema import Reference
from tools.benchmark import distribution, garment, summarize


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
