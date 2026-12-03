"""水費推估測試。

預期值依規格書：雙月基本費 + 雙月累進用水費，除以 2 攤提為單月；
依人數推估時預設每人每月 10 度（雙月 20 度/人），結果為「單月、單人」。
"""

import pytest

from app.tools.water import WaterCost, estimate_monthly_water, progressive_water_fee


@pytest.mark.parametrize(
    ("bimonthly_cubic_meters", "expected"),
    [
        (0.0, 0.0),
        (20.0, 100.0),  # 第一級距
        (40.0, 200.0),  # 第一級距上限
        (60.0, 304.0),  # 200 + 20 * 5.2
        (100.0, 512.0),  # 200 + 60 * 5.2
        (500.0, 2862.0),  # 跨到第四級距
        (2100.0, 13372.0),  # 跨全部級距
    ],
)
def test_progressive_water_fee(bimonthly_cubic_meters: float, expected: float) -> None:
    assert progressive_water_fee(bimonthly_cubic_meters) == expected


def test_progressive_water_fee_negative_raises() -> None:
    with pytest.raises(ValueError):
        progressive_water_fee(-1.0)


def test_fee_water_false_means_included_is_zero() -> None:
    # fee_water=False：水費已內含於租金 → 額外水費 0.0（優先於其他條件）
    result = estimate_monthly_water(fee_water=False, fixed_monthly_fee=300.0)
    assert isinstance(result, WaterCost)
    assert result.monthly_water_bill == 0.0
    assert result.missing_info == []
    assert result.is_estimated is False


def test_fixed_monthly_fee_takes_priority_over_usage() -> None:
    result = estimate_monthly_water(fixed_monthly_fee=150.26, bimonthly_cubic_meters=100.0)
    assert result.monthly_water_bill == 150.3
    assert result.is_estimated is False


@pytest.mark.parametrize(
    ("bimonthly_cubic_meters", "meter_size", "expected"),
    [
        (0.0, "20mm", 68.0),  # 只有基本費 136 / 2
        (20.0, "20mm", 118.0),
        (100.0, "20mm", 324.0),
        (500.0, "20mm", 1499.0),
        (2100.0, "20mm", 6754.0),
        (20.0, "13mm", 67.0),  # 基本費 34 / 2
    ],
)
def test_usage_based_bill(bimonthly_cubic_meters: float, meter_size: str, expected: float) -> None:
    result = estimate_monthly_water(
        bimonthly_cubic_meters=bimonthly_cubic_meters, meter_size=meter_size
    )
    assert result.monthly_water_bill == expected
    assert result.is_estimated is False


def test_default_meter_size_is_20mm() -> None:
    result = estimate_monthly_water(bimonthly_cubic_meters=20.0)
    assert result.monthly_water_bill == 118.0


def test_usage_shared_by_occupants_is_per_person() -> None:
    # 整支水表單月 324.0，2 人分攤 → 單人 162.0
    result = estimate_monthly_water(bimonthly_cubic_meters=100.0, occupants=2)
    assert result.monthly_water_bill == 162.0


def test_occupants_estimate_single_person() -> None:
    # 1 人：雙月 20 度 → (136 + 100) / 2 = 118.0
    result = estimate_monthly_water(occupants=1)
    assert result.monthly_water_bill == 118.0
    assert result.is_estimated is True


def test_occupants_estimate_two_people_per_person() -> None:
    # 2 人：雙月 40 度 → (136 + 200) / 2 = 168.0 → 單人 84.0
    result = estimate_monthly_water(occupants=2)
    assert result.monthly_water_bill == 84.0
    assert result.is_estimated is True


def test_occupants_estimate_three_people_per_person() -> None:
    # 3 人：雙月 60 度 → (136 + 304) / 2 = 220.0 → 單人 73.333 → 73.3
    result = estimate_monthly_water(occupants=3)
    assert result.monthly_water_bill == 73.3


def test_usage_takes_priority_over_occupants_estimate() -> None:
    result = estimate_monthly_water(bimonthly_cubic_meters=100.0, occupants=1)
    assert result.monthly_water_bill == 324.0
    assert result.is_estimated is False


def test_all_missing_returns_none_with_missing_info() -> None:
    result = estimate_monthly_water()
    assert result.monthly_water_bill is None
    assert result.missing_info == ["fixed_monthly_fee", "bimonthly_cubic_meters", "occupants"]


@pytest.mark.parametrize("occupants", [0, -1])
def test_invalid_occupants_marks_missing(occupants: int) -> None:
    result = estimate_monthly_water(occupants=occupants)
    assert result.monthly_water_bill is None
    assert "occupants" in result.missing_info


def test_unknown_meter_size_raises() -> None:
    with pytest.raises(ValueError):
        estimate_monthly_water(bimonthly_cubic_meters=20.0, meter_size="50mm")


def test_negative_usage_raises() -> None:
    with pytest.raises(ValueError):
        estimate_monthly_water(bimonthly_cubic_meters=-5.0)


def test_fee_water_true_means_extra_fee_is_computed() -> None:
    result = estimate_monthly_water(fee_water=True, bimonthly_cubic_meters=20.0)
    assert result.monthly_water_bill == 118.0


def test_fee_water_none_is_computed_not_assumed_included() -> None:
    result = estimate_monthly_water(fee_water=None, bimonthly_cubic_meters=20.0)
    assert result.monthly_water_bill == 118.0
    