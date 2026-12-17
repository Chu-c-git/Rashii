"""eval/metrics.py：指標都是純函式，用手算的小例子驗證。"""

import pytest

from eval.metrics import (
    Estimate,
    ape,
    coverage,
    critic_effect,
    interval_hit,
    interval_hit_rate,
    mape,
    mean_relative_width,
    median_ape,
    paired_bootstrap_ci,
    relative_width,
    summarize_arm,
)


def est(point, low=None, high=None, insufficient=False):
    return Estimate(
        low=low if low is not None else point,
        point=point,
        high=high if high is not None else point,
        insufficient_sample=insufficient,
    )


def test_ape_and_mape():
    assert ape(11_000, 10_000) == pytest.approx(0.1)
    assert ape(9_000, 10_000) == pytest.approx(0.1)
    assert mape([(11_000, 10_000), (15_000, 20_000)]) == pytest.approx((0.1 + 0.25) / 2)
    assert median_ape([(11_000, 10_000), (15_000, 20_000), (20_000, 20_000)]) == pytest.approx(0.1)
    assert mape([]) is None and median_ape([]) is None


def test_ape_rejects_non_positive_actual():
    with pytest.raises(ValueError):
        ape(100, 0)


def test_interval_hit_includes_endpoints():
    assert interval_hit(9_000, 11_000, 11_000)
    assert interval_hit(9_000, 11_000, 9_000)
    assert not interval_hit(9_000, 11_000, 11_001)
    assert interval_hit_rate([(9, 11, 10), (9, 11, 12)]) == 0.5
    assert interval_hit_rate([]) is None


def test_relative_width():
    assert relative_width(8_000, 10_000, 12_000) == pytest.approx(0.4)
    assert mean_relative_width([(8, 10, 12), (10, 10, 10)]) == pytest.approx(0.2)
    with pytest.raises(ValueError):
        relative_width(0, 0, 0)


def test_usable_and_coverage():
    rows = [est(10_000), est(0, insufficient=True), Estimate(), est(5_000)]
    assert [e.usable for e in rows] == [True, False, False, True]
    assert coverage(rows) == 0.5
    assert coverage([]) == 0.0


def test_critic_effect_categories():
    pairs = [
        (est(12_000), est(10_500), 10_000),  # 誤差 2000 → 500：變小
        (est(10_500), est(10_500), 10_000),  # 沒變
        (est(10_500), est(13_000), 10_000),  # 變大
        (est(0, insufficient=True), est(10_000), 10_000),  # 無法比較
    ]
    assert critic_effect(pairs) == {"smaller": 1, "unchanged": 1, "larger": 1, "not_comparable": 1}


def test_paired_bootstrap_is_reproducible_and_brackets_the_mean():
    diffs = [0.1, 0.2, 0.05, 0.3, -0.1, 0.15]
    first = paired_bootstrap_ci(diffs, iterations=2000)
    assert first == paired_bootstrap_ci(diffs, iterations=2000)
    mean, low, high = first
    assert mean == pytest.approx(sum(diffs) / len(diffs))
    assert low <= mean <= high
    assert paired_bootstrap_ci([]) is None


def test_bootstrap_of_constant_differences_has_zero_width():
    assert paired_bootstrap_ci([0.2] * 5, iterations=100) == pytest.approx((0.2, 0.2, 0.2))


def test_summarize_arm_uses_all_rows_for_coverage_only():
    rows = [(est(11_000, 9_000, 12_000), 10_000), (est(0, insufficient=True), 8_000)]
    s = summarize_arm(rows)
    assert s["n_total"] == 2 and s["n_usable"] == 1 and s["coverage"] == 0.5
    assert s["mape"] == pytest.approx(0.1)
    assert s["interval_hit_rate"] == 1.0
    assert s["mean_relative_width"] == pytest.approx(3_000 / 11_000)
