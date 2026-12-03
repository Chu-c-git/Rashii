"""電費精算測試。

預期值依規格書的雙月累進級距手算（2 個月總度數代入級距，再除以 2 攤提為單月）。
月份：6–9 月為夏月，其餘為非夏月。
"""

import pytest

from app.tools.electricity import ElectricityCost, compare_electricity, taipower_bill

SUMMER = 7
NON_SUMMER = 1


@pytest.mark.parametrize(
    ("monthly_kwh", "month", "expected"),
    [
        (0.0, SUMMER, 0.0),  # 零度數
        (100.0, SUMMER, 178.0),  # 只用到第一級距（夏月）
        (100.0, NON_SUMMER, 178.0),  # 第一級距夏/非夏同價
        (120.0, SUMMER, 213.6),  # 雙月 240 度，剛好第一級距上限
        (120.5, SUMMER, 214.9),  # 雙月 241 度，跨入第二級距（夏）
        (120.5, NON_SUMMER, 214.7),  # 同度數，非夏月較便宜
        (400.0, SUMMER, 1015.1),  # 雙月 800 度，跨三個級距（夏）
        (400.0, NON_SUMMER, 907.3),  # 同度數，非夏月
        (1100.0, SUMMER, 5241.1),  # 雙月 2200 度，跨全部六個級距（夏）
        (1100.0, NON_SUMMER, 4352.3),  # 同度數，非夏月
    ],
)
def test_taipower_bill_monthly_amortized(monthly_kwh: float, month: int, expected: float) -> None:
    assert taipower_bill(monthly_kwh, month) == expected


@pytest.mark.parametrize("month", [6, 7, 8, 9])
def test_taipower_bill_summer_months(month: int) -> None:
    assert taipower_bill(400.0, month) == 1015.1


@pytest.mark.parametrize("month", [1, 2, 3, 4, 5, 10, 11, 12])
def test_taipower_bill_non_summer_months(month: int) -> None:
    assert taipower_bill(400.0, month) == 907.3


def test_taipower_bill_missing_kwh_returns_none() -> None:
    assert taipower_bill(None, SUMMER) is None


@pytest.mark.parametrize("month", [0, 13, -1])
def test_taipower_bill_invalid_month_raises(month: int) -> None:
    with pytest.raises(ValueError):
        taipower_bill(100.0, month)


def test_taipower_bill_negative_kwh_raises() -> None:
    with pytest.raises(ValueError):
        taipower_bill(-1.0, SUMMER)


def test_compare_without_landlord_rate() -> None:
    result = compare_electricity(400.0, SUMMER)
    assert isinstance(result, ElectricityCost)
    assert result.taipower_price == 1015.1
    assert result.landlord_price is None
    assert result.difference is None
    assert result.missing_info == []


def test_compare_landlord_more_expensive() -> None:
    result = compare_electricity(400.0, SUMMER, landlord_rate_per_kwh=4.0)
    assert result.taipower_price == 1015.1
    assert result.landlord_price == 1600.0
    assert result.difference == 584.9


def test_compare_landlord_more_expensive_non_summer() -> None:
    result = compare_electricity(400.0, NON_SUMMER, landlord_rate_per_kwh=4.0)
    assert result.landlord_price == 1600.0
    assert result.difference == 692.7


def test_compare_landlord_cheaper_gives_negative_difference() -> None:
    result = compare_electricity(400.0, SUMMER, landlord_rate_per_kwh=2.0)
    assert result.landlord_price == 800.0
    assert result.difference == -215.1


def test_compare_fee_electricity_false_means_included_is_zero() -> None:
    # fee_electricity=False：電費已內含於租金 → 額外電費 0.0
    result = compare_electricity(400.0, SUMMER, landlord_rate_per_kwh=4.0, fee_electricity=False)
    assert result.taipower_price == 0.0
    assert result.landlord_price is None
    assert result.difference is None
    assert result.missing_info == []


def test_compare_fee_included_does_not_need_kwh() -> None:
    result = compare_electricity(None, SUMMER, fee_electricity=False)
    assert result.taipower_price == 0.0
    assert result.missing_info == []


def test_compare_missing_kwh_marks_missing_info() -> None:
    result = compare_electricity(None, SUMMER, landlord_rate_per_kwh=4.0)
    assert result.taipower_price is None
    assert result.landlord_price is None
    assert result.difference is None
    assert result.missing_info == ["monthly_kwh"]


def test_compare_added_water_heater_kwh_is_summed_by_tool() -> None:
    # 基本 100 度 + 電熱水器加計 300 度 = 400 度
    result = compare_electricity(100.0, SUMMER, added_monthly_kwh=300.0)
    assert result.taipower_price == 1015.1


def test_compare_fee_electricity_true_means_extra_fee_is_computed() -> None:
    # fee_electricity=True：租金未包含電費 → 需額外計算
    result = compare_electricity(400.0, SUMMER, fee_electricity=True)
    assert result.taipower_price == 1015.1


def test_compare_fee_electricity_none_is_computed_not_assumed_included() -> None:
    result = compare_electricity(400.0, SUMMER, fee_electricity=None)
    assert result.taipower_price == 1015.1
