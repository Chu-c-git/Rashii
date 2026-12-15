"""單月真實居住總成本彙整。

所有項目皆為「單月」金額（元/月）。水／電／瓦斯若為已內含，上游模組應回傳 0.0；
若為 None（缺漏）則本函數回傳 None 並標記 missing_info，不靜默猜測。
押金（押金金額 ÷ 租期月數）攤提為元/月：gross 不含押金，included_deposits 為 gross 加上押金攤提。
"""

from dataclasses import dataclass, field


@dataclass
class TotalCostResult:
    gross_monthly_cost: float | None  # 單月毛支出（元/月），不含押金攤提
    included_deposits_monthly_cost: float | None  # 毛支出 + 押金攤提（元/月）；押金缺漏時為 None
    net_monthly_cost: float | None  # 扣除補貼後的單月淨支出（元/月），最低 0.0，不含押金攤提
    amortized_deposit_monthly: float | None = None  # 押金攤提（元/月）
    missing_info: list[str] = field(default_factory=list)


def amortized_monthly_deposit(
    deposit_amount: float | None, lease_months: int | None
) -> float | None:
    """押金攤提為元/月：deposit_amount ÷ lease_months。任一缺漏或租期 ≤ 0 → None。"""
    if deposit_amount is None or lease_months is None or lease_months <= 0:
        return None
    if deposit_amount < 0:
        raise ValueError(f"deposit_amount 不可為負數，收到 {deposit_amount}")
    return round(deposit_amount / lease_months, 1)


def calculate_total_monthly_cost(
    rent_monthly: float | None,
    mgmt_fee_monthly: float | None,
    monthly_electricity_bill: float | None,
    monthly_water_bill: float | None,
    monthly_gas_bill: float | None,
    other_monthly_fees: float | None = 0.0,
    actual_monthly_subsidy: float | None = 0.0,
    deposit_amount: float | None = None,
    lease_months: int | None = None,
    commute_monthly_cost: float | None = None,
) -> TotalCostResult:
    """彙整單月真實居住成本。

    gross = 租金 + 管理費 + 電 + 水 + 瓦斯 + 其他雜費（不含押金）
    included_deposits = gross + 押金攤提（元/月）
    net = round(max(0.0, gross − 單月補貼), 1)
    必要項目（租金、管理費、電、水、瓦斯）為 None → 回傳 None 並列出 missing_info；
    其他雜費與補貼為選填，None 視為 0.0。
    commute_monthly_cost 僅保留在通勤指標中，本函數刻意不納入居住成本。
    """
    del commute_monthly_cost
    deposit_monthly = amortized_monthly_deposit(deposit_amount, lease_months)

    required: list[tuple[str, float | None]] = [
        ("rent_monthly", rent_monthly),
        ("mgmt_fee_monthly", mgmt_fee_monthly),
        ("monthly_electricity_bill", monthly_electricity_bill),
        ("monthly_water_bill", monthly_water_bill),
        ("monthly_gas_bill", monthly_gas_bill),
    ]
    for name, value in required:
        if value is not None and value < 0:
            raise ValueError(f"{name} 不可為負數，收到 {value}")
    other = 0.0 if other_monthly_fees is None else other_monthly_fees
    subsidy = 0.0 if actual_monthly_subsidy is None else actual_monthly_subsidy
    if other < 0 or subsidy < 0:
        raise ValueError("other_monthly_fees 與 actual_monthly_subsidy 不可為負數")

    missing = [name for name, value in required if value is None]
    if missing:
        return TotalCostResult(
            gross_monthly_cost=None,
            included_deposits_monthly_cost=None,
            net_monthly_cost=None,
            amortized_deposit_monthly=deposit_monthly,
            missing_info=missing,
        )

    gross = sum(value for _, value in required if value is not None) + other
    included = None if deposit_monthly is None else round(gross + deposit_monthly, 1)
    return TotalCostResult(
        gross_monthly_cost=round(gross, 1),
        included_deposits_monthly_cost=included,
        net_monthly_cost=round(max(0.0, gross - subsidy), 1),
        amortized_deposit_monthly=deposit_monthly,
    )
