from dataclasses import replace

import pytest

from fit.domain.fit import (
    FitPolicy,
    Garment,
    Measurement,
    Method,
    Request,
    SizeError,
    Variant,
    VariantKey,
    Zone,
    compare_zone,
    millimetres,
)


def pair(waist=390, inseam=810):
    return Garment(Measurement(Zone.WAIST, waist), Measurement(Zone.INSEAM, inseam))


def jeans(waist=395, label="30", shop="sample"):
    return Variant(
        VariantKey(shop, "B-410-blue", "blue", "02", "W" + label + "/L32"),
        "B410-" + label + "-32",
        "B",
        pair(waist),
    )


def anna():
    return Request("B-410-blue", pair())


@pytest.mark.parametrize(
    ("mm", "delta", "loss"), [(375, -15, 10), (385, -5, 0), (390, 0, 0), (395, 5, 0), (396, 6, 1)]
)
def test_sign_and_distance(mm, delta, loss):
    d = compare_zone(pair().waist, pair(mm).waist)
    assert (d.delta, d.distance) == (delta, loss)


def test_tf04():
    p = FitPolicy()
    result = p.decide(anna(), p.compare(anna(), [jeans(395), jeans(393, "29")]))
    assert (
        len(result.candidates) == 2
        and result.reason == "within_tolerance"
        and result.winner is None
    )
    assert result.candidates[0].zones[Zone.WAIST].tolerance == 5


def test_units_and_methods():
    assert millimetres("39.05", "cm") == 391 and millimetres("32", "in") == 813
    for bad in ("kg", "oz"):
        with pytest.raises(SizeError):
            millimetres(39, bad)
    with pytest.raises(SizeError):
        compare_zone(pair().waist, replace(pair().waist, method=Method.BODY))
    with pytest.raises(SizeError):
        Measurement(Zone.HIP, 390, -1)
    with pytest.raises(SizeError):
        Measurement(Zone.HIP, 39.5)
    with pytest.raises(SizeError):
        replace(jeans().key, batch="")


def test_cut_and_partial():
    p = FitPolicy()
    other = replace(jeans(), garment=replace(pair(), cut="wide", hip=Measurement(Zone.HIP, 500)))
    compared = p.compare(anna(), [other])
    assert p.decide(anna(), compared).required == "hip_flat_cm"
    assert p.decide(replace(anna(), allow_partial=True), compared).status == "compare"
    assert p.decide(anna(), []).status == "abstain"


def test_independent_repeat_measurement():
    from tools.measure import audit

    rows = [
        dict(
            operator=who,
            pair=str(p),
            waist_mm=str(390 + gap),
            inseam_mm="810",
            hip_mm="450",
            rise_mm="250",
        )
        for p in range(30)
        for who, gap in [("A", 0), ("B", 5)]
    ]
    assert audit(rows)["zones"]["waist_mm"]["over_5"] == 0
    with pytest.raises(ValueError):
        audit(rows[:-1])
    with pytest.raises(ValueError):
        audit([*rows, rows[0]])


def test_invalid_garment_and_units():
    for value in (None, "", "abc", "inf", "0.001", "200.10", "-0.1"):
        with pytest.raises(SizeError):
            millimetres(value, "cm")
    for field in ("waist", "inseam"):
        with pytest.raises(SizeError):
            replace(pair(), **{field: None})
    for stretch in (False, 1.2, 101, -1):
        with pytest.raises(SizeError):
            replace(pair(), stretch=stretch)
    with pytest.raises(SizeError):
        replace(anna(), preference="ignored")


def test_tf04_checks_whole_grid_and_offline_agrees():
    from fit.domain.features import FeatureBuilder
    from fit.domain.fit import FitScore
    from ml.train import grid_decision

    policy = FitPolicy()
    options = policy.compare(anna(), [jeans(395), jeans(375, "29"), jeans(397, "31")])
    scores = {
        row.item.sku: FitScore(row.item.sku, score, 0.2)
        for row, score in zip(options, (0.95, 0.85, 0.7), strict=True)
    }
    decision = policy.decide(anna(), options, scores)
    assert (
        decision.status == "compare"
        and decision.reason == "within_tolerance"
        and not decision.winner
    )
    assert [v.item.key.size for v in decision.candidates] == ["W30/L32", "W31/L32"]
    vectors = [FeatureBuilder().build(anna(), row) for row in options]
    assert grid_decision(vectors, list(reversed(scores.values()))) is None


def test_close_scores_include_the_exact_boundary():
    from fit.domain.fit import FitScore

    policy = FitPolicy()
    options = policy.compare(anna(), [jeans(395), jeans(375, "29")])
    first, second = [x.item.sku for x in options]
    scores = {first: FitScore(first, 0.81, 0.8), second: FitScore(second, 0.79, 0.1)}
    assert policy.decide(anna(), options, scores).winner == second
    scores[second] = FitScore(second, 0.78999, 0.1)
    assert policy.decide(anna(), options, scores).winner == first
    assert not FitScore("a", True, 0.1).valid()
    assert not FitScore("a", 10**400, 0.1).valid()
