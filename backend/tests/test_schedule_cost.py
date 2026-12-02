"""替代方案總代價的測試。"""

import pytest

from app.tools.schedule_cost import (
    TIME_VALUE_RATIO,
    reschedule_cost_ntd,
    revisit_cost_ntd,
    score_alternative,
    time_cost_ntd,
)


def test_time_is_valued_at_half_of_wage():
    # US DOT 2016：市區個人出行以時薪 50% 計 → 60 分鐘、時薪 200 元 = 100 元
    assert TIME_VALUE_RATIO == 0.5
    assert time_cost_ntd(60, 200) == pytest.approx(100)
    assert time_cost_ntd(-30, 200) == pytest.approx(-50)  # 省時間是負的成本


def test_revisit_cost_is_fare_plus_time():
    # 來回 40 分鐘、票價 50 元、時薪 196 元 → 50 + 40/60 × 196 × 0.5
    assert revisit_cost_ntd(40, 50, 196) == pytest.approx(50 + 40 / 60 * 196 * 0.5)


def test_reschedule_cost_grows_with_refusal_rate():
    low = reschedule_cost_ntd(listing_value_ntd=300, hourly_wage_ntd=180, refusal_rate=0.0)
    high = reschedule_cost_ntd(listing_value_ntd=300, hourly_wage_ntd=180, refusal_rate=1.0)
    assert low == pytest.approx(10 / 60 * 180)  # 只剩溝通時間
    assert high == pytest.approx(10 / 60 * 180 + 300)


def test_total_is_sum_of_parts():
    cost = score_alternative(
        extra_money_ntd=150,
        extra_minutes=60,
        hourly_wage_ntd=200,
        dropped_value_ntd=300,
        reschedule_ntd=40,
    )
    assert cost.extra_money_ntd == 150
    assert cost.time_cost_ntd == 100
    assert cost.dropped_cost_ntd == 300
    assert cost.reschedule_cost_ntd == 40
    assert cost.total_ntd == 590


def test_rejects_invalid_inputs():
    with pytest.raises(ValueError):
        time_cost_ntd(10, hourly_wage_ntd=-1)
    with pytest.raises(ValueError):
        reschedule_cost_ntd(100, 200, refusal_rate=1.5)
    with pytest.raises(ValueError):
        score_alternative(0, 0, 200, dropped_value_ntd=-1)
