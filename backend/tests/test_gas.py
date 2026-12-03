"""瓦斯費推估測試（選項 A / B / C）。

從量費 11.52 元/度；雙月基本費 A 燈 120.0、B 燈 170.0；
選項 C：monthly = round((雙月帳單 / 2) / 分攤人數, 1)。
"""

import pytest

from app.tools.gas import GasCost, calculate_monthly_gas


# ---- 選項 A：租金已含瓦斯（fee_gas=False；True 代表未包含、需額外計算）----
def test_option_a_included_is_zero_and_outputs_added_kwh() -> None:
    result = calculate_monthly_gas(fee_gas=False, water_heater_monthly_kwh=80.0)
    assert isinstance(result, GasCost)
    assert result.monthly_gas_bill == 0.0
    assert result.added_monthly_kwh == 80.0
    assert result.missing_info == []


def test_option_a_takes_priority_over_mode() -> None:
    result = calculate_monthly_gas(mode="fixed", fee_gas=False, water_heater_monthly_kwh=50.0)
    assert result.monthly_gas_bill == 0.0
    assert result.added_monthly_kwh == 50.0


def test_option_a_without_heater_kwh_marks_missing() -> None:
    result = calculate_monthly_gas(fee_gas=False)
    assert result.monthly_gas_bill == 0.0
    assert result.added_monthly_kwh is None
    assert result.missing_info == ["water_heater_monthly_kwh"]


# ---- 選項 B：房東固定月費 ----
def test_option_b_default_fixed_fee_is_200() -> None:
    result = calculate_monthly_gas(mode="fixed")
    assert result.monthly_gas_bill == 200.0
    assert result.is_estimated is True
    assert result.added_monthly_kwh is None


def test_option_b_custom_fixed_fee() -> None:
    result = calculate_monthly_gas(mode="fixed", custom_monthly_fee=350.26)
    assert result.monthly_gas_bill == 350.3
    assert result.is_estimated is False


def test_option_b_custom_fee_zero_is_respected() -> None:
    result = calculate_monthly_gas(mode="fixed", custom_monthly_fee=0.0)
    assert result.monthly_gas_bill == 0.0


# ---- 選項 C：依帳單自繳／平分 ----
@pytest.mark.parametrize(
    ("cubic", "share", "lamp", "expected"),
    [
        (10.0, 1, "A", 117.6),  # (120 + 115.2) / 2
        (10.0, 2, "A", 58.8),
        (0.0, 1, "A", 60.0),  # 只有基本費 120 / 2
        (10.0, 1, "B", 142.6),  # (170 + 115.2) / 2
        (25.0, 3, "A", 68.0),  # (120 + 288) / 2 / 3
        (7.0, 2, "A", 50.2),  # (120 + 80.64) / 2 / 2 = 50.16
    ],
)
def test_option_c_bill_share(cubic: float, share: int, lamp: str, expected: float) -> None:
    result = calculate_monthly_gas(
        mode="bill_share", bimonthly_cubic_meters=cubic, share_count=share, lamp_type=lamp
    )
    assert result.monthly_gas_bill == expected
    assert result.added_monthly_kwh is None


def test_option_c_default_lamp_is_a() -> None:
    result = calculate_monthly_gas(mode="bill_share", bimonthly_cubic_meters=10.0, share_count=1)
    assert result.monthly_gas_bill == 117.6


def test_option_c_missing_cubic_meters() -> None:
    result = calculate_monthly_gas(mode="bill_share", share_count=2)
    assert result.monthly_gas_bill is None
    assert result.missing_info == ["bimonthly_cubic_meters"]


def test_option_c_missing_share_count() -> None:
    result = calculate_monthly_gas(mode="bill_share", bimonthly_cubic_meters=10.0)
    assert result.monthly_gas_bill is None
    assert result.missing_info == ["share_count"]


def test_option_c_both_missing() -> None:
    result = calculate_monthly_gas(mode="bill_share")
    assert result.monthly_gas_bill is None
    assert result.missing_info == ["bimonthly_cubic_meters", "share_count"]


@pytest.mark.parametrize("share", [0, -1])
def test_option_c_invalid_share_count_marks_missing(share: int) -> None:
    result = calculate_monthly_gas(
        mode="bill_share", bimonthly_cubic_meters=10.0, share_count=share
    )
    assert result.monthly_gas_bill is None
    assert result.missing_info == ["share_count"]


# ---- 其他 ----
def test_no_mode_and_not_included_marks_missing_mode() -> None:
    result = calculate_monthly_gas()
    assert result.monthly_gas_bill is None
    assert result.missing_info == ["mode"]


def test_unknown_mode_raises() -> None:
    with pytest.raises(ValueError):
        calculate_monthly_gas(mode="other")  # type: ignore[arg-type]


def test_unknown_lamp_type_raises() -> None:
    with pytest.raises(ValueError):
        calculate_monthly_gas(
            mode="bill_share", bimonthly_cubic_meters=10.0, share_count=1, lamp_type="C"
        )


def test_negative_cubic_meters_raises() -> None:
    with pytest.raises(ValueError):
        calculate_monthly_gas(mode="bill_share", bimonthly_cubic_meters=-1.0, share_count=1)


def test_fee_gas_true_means_extra_fee_follows_mode() -> None:
    result = calculate_monthly_gas(mode="fixed", fee_gas=True)
    assert result.monthly_gas_bill == 200.0
    assert result.added_monthly_kwh is None


def test_fee_gas_none_is_computed_not_assumed_included() -> None:
    result = calculate_monthly_gas(mode="fixed", fee_gas=None)
    assert result.monthly_gas_bill == 200.0
    