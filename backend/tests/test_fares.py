"""交通費試算的測試。計程車費率：起程 1.25 公里 85 元，續程每 200 公尺 5 元，夜間每趟 +20 元。"""

import pytest

from app.tools.fares import is_night, taxi_fare, transit_fare


def test_taxi_within_base_distance_is_flag_fall():
    assert taxi_fare(0) == 85
    assert taxi_fare(1.0) == 85
    assert taxi_fare(1.25) == 85


def test_taxi_each_started_200m_costs_5():
    assert taxi_fare(1.26) == 90  # 超過 1.25 公里一點點，就算一段續程
    assert taxi_fare(1.45) == 90  # 剛好 200 公尺
    assert taxi_fare(1.46) == 95
    assert taxi_fare(3.25) == 135  # 續程 2 公里 = 10 段 × 5 元


def test_taxi_night_surcharge():
    assert taxi_fare(1.0, night=True) == 105


def test_taxi_rejects_negative_distance():
    with pytest.raises(ValueError):
        taxi_fare(-1)


def test_night_hours():
    assert is_night(23 * 60)
    assert is_night(2 * 60)
    assert not is_night(6 * 60)
    assert not is_night(14 * 60)


def test_transit_fare_per_leg():
    assert transit_fare(0) == 0
    assert transit_fare(3) == 75
    with pytest.raises(ValueError):
        transit_fare(-1)
