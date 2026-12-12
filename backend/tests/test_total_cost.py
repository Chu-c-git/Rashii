"""單月真實居住總成本彙整測試。

gross 不含押金；included_deposits = gross + 押金攤提（deposit_amount ÷ lease_months，元/月）。
"""

import pytest

from app.tools.total_cost import (
    TotalCostResult,
    amortized_monthly_deposit,
    calculate_total_monthly_cost,
)


def _calc(**overrides):
    params = {
        "rent_monthly": 15000.0,
        "mgmt_fee_monthly": 500.0,
        "monthly_electricity_bill": 1015.1,
        "monthly_water_bill": 118.0,
        "monthly_gas_bill": 117.6,
    }
    params.update(overrides)
    return calculate_total_monthly_cost(**params)


def test_gross_and_net_without_subsidy() -> None:
    result = _calc(other_monthly_fees=300.0)
    assert isinstance(result, TotalCostResult)
    assert result.gross_monthly_cost == 17050.7
    assert result.net_monthly_cost == 17050.7
    assert result.missing_info == []


def test_net_subtracts_monthly_subsidy() -> None:
    result = _calc(other_monthly_fees=300.0, actual_monthly_subsidy=4600.0)
    assert result.gross_monthly_cost == 17050.7
    assert result.net_monthly_cost == 12450.7


def test_optional_fees_default_to_zero() -> None:
    result = _calc()
    assert result.gross_monthly_cost == 16750.7
    result_none = _calc(other_monthly_fees=None, actual_monthly_subsidy=None)
    assert result_none.net_monthly_cost == 16750.7


def test_commute_cost_is_not_included_in_monthly_cost() -> None:
    result = _calc(commute_monthly_cost=300.0)
    assert result.gross_monthly_cost == 16750.7
    assert result.net_monthly_cost == 16750.7


def test_included_utilities_as_zero() -> None:
    result = _calc(monthly_electricity_bill=0.0, monthly_water_bill=0.0, monthly_gas_bill=0.0)
    assert result.gross_monthly_cost == 15500.0


def test_net_is_floored_at_zero() -> None:
    result = _calc(
        rent_monthly=3000.0,
        mgmt_fee_monthly=0.0,
        monthly_electricity_bill=0.0,
        monthly_water_bill=0.0,
        monthly_gas_bill=0.0,
        actual_monthly_subsidy=4600.0,
    )
    assert result.gross_monthly_cost == 3000.0
    assert result.net_monthly_cost == 0.0


def test_net_exactly_zero_when_subsidy_equals_gross() -> None:
    result = _calc(
        rent_monthly=3000.0,
        mgmt_fee_monthly=0.0,
        monthly_electricity_bill=0.0,
        monthly_water_bill=0.0,
        monthly_gas_bill=0.0,
        actual_monthly_subsidy=3000.0,
    )
    assert result.net_monthly_cost == 0.0


@pytest.mark.parametrize(
    ("field", "name"),
    [
        ("rent_monthly", "rent_monthly"),
        ("mgmt_fee_monthly", "mgmt_fee_monthly"),
        ("monthly_electricity_bill", "monthly_electricity_bill"),
        ("monthly_water_bill", "monthly_water_bill"),
        ("monthly_gas_bill", "monthly_gas_bill"),
    ],
)
def test_required_item_none_returns_none_with_missing_info(field: str, name: str) -> None:
    result = _calc(**{field: None})
    assert result.gross_monthly_cost is None
    assert result.net_monthly_cost is None
    assert result.missing_info == [name]


def test_multiple_missing_items_listed_in_order() -> None:
    result = _calc(monthly_gas_bill=None, monthly_electricity_bill=None)
    assert result.net_monthly_cost is None
    assert result.missing_info == ["monthly_electricity_bill", "monthly_gas_bill"]


def test_negative_amount_raises() -> None:
    with pytest.raises(ValueError):
        _calc(rent_monthly=-1.0)


# ---- 押金攤提（不計入總成本）----
def test_gross_excludes_deposit_and_included_deposits_adds_it() -> None:
    result = _calc(deposit_amount=30000.0, lease_months=12)
    assert result.amortized_deposit_monthly == 2500.0
    assert result.gross_monthly_cost == 16750.7  # 不含押金，與無押金時相同
    assert result.included_deposits_monthly_cost == 19250.7  # gross + 押金攤提
    assert result.net_monthly_cost == 16750.7  # 淨支出同樣不含押金


def test_amortized_monthly_deposit_rounding() -> None:
    assert amortized_monthly_deposit(30000.0, 7) == 4285.7


@pytest.mark.parametrize(
    ("amount", "months"),
    [(None, 12), (30000.0, None), (30000.0, 0), (30000.0, -3)],
)
def test_amortized_monthly_deposit_missing_or_invalid_is_none(
    amount: float | None, months: int | None
) -> None:
    assert amortized_monthly_deposit(amount, months) is None


def test_result_deposit_none_when_not_provided() -> None:
    result = _calc()
    assert result.amortized_deposit_monthly is None
    assert result.included_deposits_monthly_cost is None
    assert result.gross_monthly_cost == 16750.7


def test_included_deposits_none_when_required_item_missing() -> None:
    result = _calc(monthly_gas_bill=None, deposit_amount=30000.0, lease_months=12)
    assert result.gross_monthly_cost is None
    assert result.included_deposits_monthly_cost is None
    assert result.amortized_deposit_monthly == 2500.0
