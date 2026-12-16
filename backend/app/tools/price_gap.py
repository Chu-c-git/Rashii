"""開價與估價區間的比較（報告彙整 Agent 用來下結論，不由 LLM 計算）。"""

from dataclasses import dataclass
from typing import Literal

from app.agents.reporter.checks import LOW_CONFIDENCE

PriceLabel = Literal["開價偏高", "開價偏低", "開價合理", "資料不足以判斷"]

MAX_INTERVAL_WIDTH_RATIO = 0.30  # (上限 - 下限) / 點估計 超過此值，區間太寬，不判斷開價高低


@dataclass
class PriceGap:
    label: PriceLabel
    gap_pct: float  # 超出區間的百分比；落在區間內為 0（%，四捨五入到小數 1 位）
    point_gap_pct: float  # 開價相對點估計的差距（%，高於為正，四捨五入到小數 1 位）


def price_gap(
    asking_ntd: int, low_ntd: int, high_ntd: int, point_ntd: int, confidence: float
) -> PriceGap:
    """比較開價與估價區間（元/月）。

    高於上限：gap_pct = (開價 - 上限) / 上限 × 100；低於下限：gap_pct = (下限 - 開價) / 下限 × 100。
    point_gap_pct = (開價 - 點估計) / 點估計 × 100。
    信心低於 LOW_CONFIDENCE，或區間寬度 / 點估計 超過 MAX_INTERVAL_WIDTH_RATIO 時，
    估價不夠可靠，label 一律為「資料不足以判斷」（差距數字仍照算）。
    """
    if low_ntd <= 0 or high_ntd <= 0 or asking_ntd <= 0 or point_ntd <= 0:
        raise ValueError("開價、估價區間與點估計都必須是正數（元/月）")
    if low_ntd > high_ntd:
        raise ValueError(f"估價下限 {low_ntd} 大於上限 {high_ntd}")
    point_gap = round((asking_ntd - point_ntd) / point_ntd * 100, 1)

    if asking_ntd > high_ntd:
        label, gap = "開價偏高", round((asking_ntd - high_ntd) / high_ntd * 100, 1)
    elif asking_ntd < low_ntd:
        label, gap = "開價偏低", round((low_ntd - asking_ntd) / low_ntd * 100, 1)
    else:
        label, gap = "開價合理", 0.0

    # 用「not >=」讓 NaN 也被視為信心不足
    too_uncertain = (
        not confidence >= LOW_CONFIDENCE
        or (high_ntd - low_ntd) / point_ntd > MAX_INTERVAL_WIDTH_RATIO
    )
    return PriceGap("資料不足以判斷" if too_uncertain else label, gap, point_gap)
