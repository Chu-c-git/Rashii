"""瓦斯費推估（欣欣天然氣，A、B 燈表採雙月抄表計費）。

三種模式：
- 選項 A：租金已含瓦斯（fee_gas=False；True = 未包含、需額外計算）→ 0.0，
  並輸出電熱水器加計度數交由電費模組併入。
- 選項 B：房東固定月費（mode="fixed"），預設 200.0 元/月。
- 選項 C：依帳單自繳／平分（mode="bill_share"）。
所有輸出金額以 round(value, 1) 處理。
"""

from dataclasses import dataclass, field
from typing import Literal

GAS_RATE_PER_DEGREE = 11.52  # 從量費單價（元/度），115/03/01 起適用
# 雙月基本費（元/2 月）：A 燈（3–5 燈，預設家用）、B 燈
BIMONTHLY_BASIC_FEE: dict[str, float] = {"A": 120.0, "B": 170.0}
DEFAULT_LAMP_TYPE = "A"
DEFAULT_FIXED_MONTHLY_FEE = 200.0  # 選項 B 預設（元/月）

GasMode = Literal["fixed", "bill_share"]


@dataclass
class GasCost:
    """單月瓦斯費推估結果（元/月）。"""

    monthly_gas_bill: float | None
    added_monthly_kwh: float | None = None  # 選項 A：電熱水器單月加計度數（度/月），由呼叫端提供
    is_estimated: bool = False  # 使用預設固定月費時為 True
    missing_info: list[str] = field(default_factory=list)


def calculate_monthly_gas(
    mode: GasMode | None = None,
    fee_gas: bool | None = None,
    water_heater_monthly_kwh: float | None = None,
    custom_monthly_fee: float | None = None,
    bimonthly_cubic_meters: float | None = None,
    share_count: int | None = None,
    lamp_type: str = DEFAULT_LAMP_TYPE,
) -> GasCost:
    """計算單月瓦斯費（元/月）。

    fee_gas=False（瓦斯已內含於租金）時優先於 mode；True 或 None（未標示）則依 mode 計算。
    """
    if fee_gas is False:
        missing = [] if water_heater_monthly_kwh is not None else ["water_heater_monthly_kwh"]
        return GasCost(
            monthly_gas_bill=0.0,
            added_monthly_kwh=water_heater_monthly_kwh,
            missing_info=missing,
        )

    if mode is None:
        return GasCost(monthly_gas_bill=None, missing_info=["mode"])
    if mode not in ("fixed", "bill_share"):
        raise ValueError(f"未知的 mode：{mode!r}")

    if mode == "fixed":
        if custom_monthly_fee is None:
            return GasCost(monthly_gas_bill=DEFAULT_FIXED_MONTHLY_FEE, is_estimated=True)
        return GasCost(monthly_gas_bill=round(custom_monthly_fee, 1))

    # 選項 C：bill_share
    if lamp_type not in BIMONTHLY_BASIC_FEE:
        raise ValueError(f"不支援的燈表 {lamp_type!r}，可用：{sorted(BIMONTHLY_BASIC_FEE)}")
    if bimonthly_cubic_meters is not None and bimonthly_cubic_meters < 0:
        raise ValueError(f"bimonthly_cubic_meters 不可為負數，收到 {bimonthly_cubic_meters}")

    missing: list[str] = []
    if bimonthly_cubic_meters is None:
        missing.append("bimonthly_cubic_meters")
    if share_count is None or share_count < 1:
        missing.append("share_count")
    if missing:
        return GasCost(monthly_gas_bill=None, missing_info=missing)

    assert bimonthly_cubic_meters is not None and share_count is not None
    bimonthly_total = BIMONTHLY_BASIC_FEE[lamp_type] + bimonthly_cubic_meters * GAS_RATE_PER_DEGREE
    return GasCost(monthly_gas_bill=round((bimonthly_total / 2) / share_count, 1))

    