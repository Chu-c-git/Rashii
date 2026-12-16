"""評估指標：全部是純函式，不連網、不呼叫 LLM，方便單元測試。

真實租金（rent_ntd）是 591 的開價（asking price），不是成交價。
「可用估價」＝有點估計、且不是樣本不足；沒有可用估價的物件不算進準確度，但算進涵蓋率。
"""

import random
import statistics
from dataclasses import dataclass

CRITIC_UNCHANGED_TOLERANCE_NTD = 1.0  # 兩個點估計的絕對誤差相差不到此值（元/月）視為「沒變」
BOOTSTRAP_ITERATIONS = 10_000
BOOTSTRAP_SEED = 20261217


@dataclass(frozen=True)
class Estimate:
    """單一物件、單一組別的估價結果；low／point／high 單位為元/月。"""

    low: float | None = None
    point: float | None = None
    high: float | None = None
    insufficient_sample: bool = False

    @property
    def usable(self) -> bool:
        return not self.insufficient_sample and self.point is not None and self.point > 0


def ape(point: float, actual: float) -> float:
    """絕對百分比誤差 |點估計 - 實際| / 實際（0~，1.0 = 100%）。"""
    if actual <= 0:
        raise ValueError("actual 必須大於 0")
    return abs(point - actual) / actual


def mape(pairs: list[tuple[float, float]]) -> float | None:
    """pairs：[(點估計, 實際)]；沒有資料回傳 None。"""
    return statistics.fmean(ape(p, a) for p, a in pairs) if pairs else None


def median_ape(pairs: list[tuple[float, float]]) -> float | None:
    return statistics.median(ape(p, a) for p, a in pairs) if pairs else None


def interval_hit(low: float, high: float, actual: float) -> bool:
    """實際租金是否落在 [low, high]（含端點）。"""
    return low <= actual <= high


def interval_hit_rate(rows: list[tuple[float, float, float]]) -> float | None:
    """rows：[(low, high, 實際)]。"""
    return statistics.fmean(interval_hit(lo, hi, a) for lo, hi, a in rows) if rows else None


def relative_width(low: float, point: float, high: float) -> float:
    """區間相對寬度 (high - low) / point。"""
    if point <= 0:
        raise ValueError("point 必須大於 0")
    return (high - low) / point


def mean_relative_width(rows: list[tuple[float, float, float]]) -> float | None:
    """rows：[(low, point, high)]。"""
    return statistics.fmean(relative_width(*r) for r in rows) if rows else None


def coverage(estimates: list[Estimate]) -> float:
    """可用估價數 / 物件總數。"""
    return sum(e.usable for e in estimates) / len(estimates) if estimates else 0.0


def critic_effect(
    pairs: list[tuple[Estimate, Estimate, float]],
    tolerance_ntd: float = CRITIC_UNCHANGED_TOLERANCE_NTD,
) -> dict[str, int]:
    """被 Critic 退回的物件，最終估價（C）的絕對誤差相對於第一輪（B）是變小、不變或變大。

    pairs：[(B 的估價, C 的估價, 實際租金)]，只放被退回過的物件。
    任一邊沒有可用估價的歸入 not_comparable，不算變好也不算變壞。
    """
    counts = {"smaller": 0, "unchanged": 0, "larger": 0, "not_comparable": 0}
    for b, c, actual in pairs:
        if not (b.usable and c.usable):
            counts["not_comparable"] += 1
            continue
        diff = abs(c.point - actual) - abs(b.point - actual)
        if abs(diff) < tolerance_ntd:
            counts["unchanged"] += 1
        elif diff < 0:
            counts["smaller"] += 1
        else:
            counts["larger"] += 1
    return counts


def paired_bootstrap_ci(
    diffs: list[float],
    iterations: int = BOOTSTRAP_ITERATIONS,
    seed: int = BOOTSTRAP_SEED,
    confidence: float = 0.95,
) -> tuple[float, float, float] | None:
    """逐物件配對差（例如 APE_A - APE_B）的平均值與 bootstrap 信賴區間。

    回傳 (平均差, 下界, 上界)；固定 seed 讓結果可重現。沒有資料回傳 None。
    """
    if not diffs:
        return None
    rng = random.Random(seed)
    n = len(diffs)
    means = sorted(statistics.fmean(rng.choices(diffs, k=n)) for _ in range(iterations))
    tail = (1 - confidence) / 2
    low = means[int(tail * iterations)]
    high = means[min(iterations - 1, int((1 - tail) * iterations))]
    return statistics.fmean(diffs), low, high


def summarize_arm(rows: list[tuple[Estimate, float]]) -> dict:
    """單一組別的指標；rows：[(估價, 實際租金)]，涵蓋率以 rows 全部為分母。"""
    used = [(e, a) for e, a in rows if e.usable]
    return {
        "n_total": len(rows),
        "n_usable": len(used),
        "coverage": coverage([e for e, _ in rows]),
        "mape": mape([(e.point, a) for e, a in used]),
        "median_ape": median_ape([(e.point, a) for e, a in used]),
        "interval_hit_rate": interval_hit_rate([(e.low, e.high, a) for e, a in used]),
        "mean_relative_width": mean_relative_width([(e.low, e.point, e.high) for e, _ in used]),
    }
