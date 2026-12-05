"""Cost_Calculator：電費精算（台電累進費率 vs 房東自訂每度計價）。

資料來源：台電一般住宅（表燈）累進費率，2026 年（115/4/1 起實施、9 月審議會決議凍漲）。
計費方式：台電為「雙月抄表計費」，級距以 2 個月總度數計算。
本模組輸入單月度數 → 乘 2 換算雙月度數 → 代入雙月級距 → 雙月帳單除以 2 攤提為單月電費。
所有輸出金額以 round(value, 1) 處理。
"""

from dataclasses import dataclass, field

# 雙月累進級距（單月級距上限 × 2）。
# 每列：(該級距雙月度數上限，最後一級用 None, 夏月每度單價（元/度）, 非夏月每度單價（元/度）)
TAIPOWER_RESIDENTIAL_TIERS: list[tuple[float | None, float, float]] = [
    (240.0, 1.78, 1.78),
    (660.0, 2.55, 2.26),
    (1000.0, 3.80, 3.13),
    (1400.0, 5.14, 4.24),
    (2000.0, 6.44, 5.27),
    (None, 8.86, 7.03),
]
# 夏月：6/1～9/30；非夏月：10/1～5/31
SUMMER_MONTHS: set[int] = {6, 7, 8, 9}


@dataclass
class ElectricityCost:
    """單月電費比較結果（元/月）。"""

    taipower_price: float | None  # 台電計價單月電費（元/月）；缺漏時為 None
    landlord_price: float | None  # 房東自訂單價單月電費（元/月）
    difference: float | None  # 房東 − 台電（元/月），正值代表房東較貴
    missing_info: list[str] = field(default_factory=list)


def _bimonthly_bill(bimonthly_kwh: float, month: int) -> float:
    """依雙月累進級距逐級累加，回傳雙月帳單（元，未進位）。"""
    is_summer = month in SUMMER_MONTHS
    total = 0.0
    lower = 0.0
    for upper, summer_rate, non_summer_rate in TAIPOWER_RESIDENTIAL_TIERS:
        rate = summer_rate if is_summer else non_summer_rate
        top = bimonthly_kwh if upper is None else min(bimonthly_kwh, upper)
        if top > lower:
            total += (top - lower) * rate
        if upper is None or bimonthly_kwh <= upper:
            break
        lower = upper
    return total


def taipower_bill(kwh: float | None, month: int) -> float | None:
    """依台電累進費率計算「單月」電費（元/月）。

    kwh 為單月度數（含電熱水器加計度數）；缺漏（None）回傳 None。
    month 為 1–12，6–9 月為夏月。
    """
    if not 1 <= month <= 12:
        raise ValueError(f"month 必須介於 1–12，收到 {month}")
    if kwh is None:
        return None
    if kwh < 0:
        raise ValueError(f"kwh 不可為負數，收到 {kwh}")
    return round(_bimonthly_bill(kwh * 2, month) / 2, 1)


def compare_electricity(
    kwh: float | None,
    month: int,
    landlord_rate_per_kwh: float | None = None,
    fee_electricity: bool | None = None,
    added_monthly_kwh: float = 0.0,
) -> ElectricityCost:
    """比較台電計價與房東自訂每度計價的單月電費差額（元/月）。

    - fee_electricity：True = 租金「未」包含電費（需額外計算）；False = 已內含於租金，
      額外電費為 0.0 且不需要度數；None（未標示）視同需額外計算，不擅自當作已內含。
    - added_monthly_kwh：電熱水器加計度數（瓦斯選項 A 輸出），由本函數加總，避免 LLM 算術。
    - 缺漏單月度數時，回傳 None 並於 missing_info 標記 "monthly_kwh"。
    """
    if fee_electricity is False:
        return ElectricityCost(taipower_price=0.0, landlord_price=None, difference=None)
    if kwh is None:
        return ElectricityCost(
            taipower_price=None,
            landlord_price=None,
            difference=None,
            missing_info=["monthly_kwh"],
        )
    if added_monthly_kwh < 0:
        raise ValueError(f"added_monthly_kwh 不可為負數，收到 {added_monthly_kwh}")

    total_kwh = kwh + added_monthly_kwh
    taipower_price = taipower_bill(total_kwh, month)
    if landlord_rate_per_kwh is None:
        return ElectricityCost(taipower_price=taipower_price, landlord_price=None, difference=None)

    landlord_price = round(total_kwh * landlord_rate_per_kwh, 1)
    assert taipower_price is not None
    difference = round(landlord_price - taipower_price, 1)
    return ElectricityCost(
        taipower_price=taipower_price,
        landlord_price=landlord_price,
        difference=difference,
    )
