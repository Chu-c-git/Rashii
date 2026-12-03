"""水費推估（臺北自來水事業處一般住宅費率）。

計費方式：雙月抄表計費。雙月基本費 + 雙月累進用水費，除以 2 攤提為單月。
輸出為「單月、單人」金額（元/月）；以 round(value, 1) 處理。
資料來源：臺北自來水事業處一般住宅費率（預設口徑 20mm）。
"""

from dataclasses import dataclass, field

# 雙月基本費（元/2 月）
BIMONTHLY_BASIC_FEE: dict[str, float] = {"20mm": 136.0, "13mm": 34.0}
DEFAULT_METER_SIZE = "20mm"

# 雙月用水累進級距（單月級距上限 × 2）：(雙月度數上限，最後一級用 None, 元/度)
BIMONTHLY_WATER_TIERS: list[tuple[float | None, float]] = [
    (40.0, 5.0),
    (120.0, 5.2),
    (400.0, 5.7),
    (2000.0, 6.5),
    (None, 7.6),
]
# 未提供度數時，預設每人每月 10 度（雙月 20 度/人）
DEFAULT_BIMONTHLY_CUBIC_METERS_PER_PERSON = 20.0


@dataclass
class WaterCost:
    """單月水費推估結果（元/月，單人）。"""

    monthly_water_bill: float | None
    is_estimated: bool = False  # 依人數預設用量推估時為 True（需標記推估值）
    missing_info: list[str] = field(default_factory=list)


def progressive_water_fee(bimonthly_cubic_meters: float) -> float:
    """依雙月累進級距計算雙月用水費（元，未含基本費、未進位）。"""
    if bimonthly_cubic_meters < 0:
        raise ValueError(f"bimonthly_cubic_meters 不可為負數，收到 {bimonthly_cubic_meters}")
    total = 0.0
    lower = 0.0
    for upper, rate in BIMONTHLY_WATER_TIERS:
        top = bimonthly_cubic_meters if upper is None else min(bimonthly_cubic_meters, upper)
        if top > lower:
            total += (top - lower) * rate
        if upper is None or bimonthly_cubic_meters <= upper:
            break
        lower = upper
    return total


def estimate_monthly_water(
    fee_water: bool | None = None,
    fixed_monthly_fee: float | None = None,
    bimonthly_cubic_meters: float | None = None,
    occupants: int | None = None,
    meter_size: str = DEFAULT_METER_SIZE,
) -> WaterCost:
    """推估單月、單人水費（元/月）。優先順序：

    1. fee_water=False（已內含於租金，True = 未包含需額外計算，None 視同需額外計算）→ 0.0
    2. 房東固定月費 fixed_monthly_fee → round(fixed_monthly_fee, 1)（視為每位房客的月費，不再分攤）
    3. 雙月度數 bimonthly_cubic_meters（整支水表）→ 單月帳單，若有 occupants 則再除以人數
    4. 僅有人數 occupants → 預設雙月每人 20 度，整支水表帳單除以 2 再除以人數（推估值）
    5. 皆缺漏 → None 並標記 missing_info
    """
    if fee_water is False:
        return WaterCost(monthly_water_bill=0.0)
    if fixed_monthly_fee is not None:
        return WaterCost(monthly_water_bill=round(fixed_monthly_fee, 1))

    if meter_size not in BIMONTHLY_BASIC_FEE:
        raise ValueError(f"不支援的口徑 {meter_size!r}，可用：{sorted(BIMONTHLY_BASIC_FEE)}")
    if bimonthly_cubic_meters is not None and bimonthly_cubic_meters < 0:
        raise ValueError(f"bimonthly_cubic_meters 不可為負數，收到 {bimonthly_cubic_meters}")

    if occupants is not None and occupants < 1:
        return WaterCost(monthly_water_bill=None, missing_info=["occupants"])

    basic_fee = BIMONTHLY_BASIC_FEE[meter_size]
    if bimonthly_cubic_meters is not None:
        share = occupants if occupants is not None else 1
        bimonthly_bill = basic_fee + progressive_water_fee(bimonthly_cubic_meters)
        return WaterCost(monthly_water_bill=round(bimonthly_bill / 2 / share, 1))

    if occupants is not None:
        usage = DEFAULT_BIMONTHLY_CUBIC_METERS_PER_PERSON * occupants
        bimonthly_bill = basic_fee + progressive_water_fee(usage)
        monthly_per_person = round(bimonthly_bill / 2 / occupants, 1)
        return WaterCost(monthly_water_bill=monthly_per_person, is_estimated=True)

    return WaterCost(
        monthly_water_bill=None,
        missing_info=[
            "fixed_monthly_fee",
            "bimonthly_cubic_meters",
            "occupants",
        ],
    )
