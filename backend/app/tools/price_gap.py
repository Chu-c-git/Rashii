"""開價與估價區間的比較（報告彙整 Agent 用來下結論，不由 LLM 計算）。"""

from dataclasses import dataclass
from typing import Literal

PriceLabel = Literal["開價偏高", "開價偏低", "開價合理"]


@dataclass
class PriceGap:
    label: PriceLabel
    gap_pct: float  # 超出區間的百分比；落在區間內為 0（%，四捨五入到小數 1 位）


def price_gap(asking_ntd: int, low_ntd: int, high_ntd: int) -> PriceGap:
    """比較開價與估價區間（元/月）。

    高於上限：gap_pct = (開價 - 上限) / 上限 × 100；低於下限：gap_pct = (下限 - 開價) / 下限 × 100。
    """
    if low_ntd <= 0 or high_ntd <= 0 or asking_ntd <= 0:
        raise ValueError("開價與估價區間都必須是正數（元/月）")
    if low_ntd > high_ntd:
        raise ValueError(f"估價下限 {low_ntd} 大於上限 {high_ntd}")
    if asking_ntd > high_ntd:
        return PriceGap("開價偏高", round((asking_ntd - high_ntd) / high_ntd * 100, 1))
    if asking_ntd < low_ntd:
        return PriceGap("開價偏低", round((low_ntd - asking_ntd) / low_ntd * 100, 1))
    return PriceGap("開價合理", 0.0)
