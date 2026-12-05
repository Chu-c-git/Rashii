"""多物件排序與敏感度分析所需的純函數（金額單位：元/月）。

排序成本 = 單月淨支出 + 通勤成本 ；押金攤提不計入。
所有輸出金額以 round(value, 1) 處理。
"""

from collections.abc import Mapping, Sequence


def ranking_cost(
    net_monthly_cost: float | None,
    commute_monthly_cost: float,
) -> float | None:
    """排序用的單月總成本。淨支出缺漏（None）時回傳 None，代表無法排序。"""
    if commute_monthly_cost < 0:
        raise ValueError("commute_monthly_cost 不可為負數")
    if net_monthly_cost is None:
        return None
    return round(net_monthly_cost + commute_monthly_cost, 1)


def rank_by_cost(costs: Sequence[tuple[str, float | None]]) -> list[str]:
    """依成本由低到高排序 id；成本為 None 者不列入；同成本維持輸入順序。"""
    ranked = [(listing_id, cost) for listing_id, cost in costs if cost is not None]
    ranked.sort(key=lambda item: item[1])  # sort 為穩定排序
    return [listing_id for listing_id, _ in ranked]


def rank_displacement(base_ranking: Sequence[str], other_ranking: Sequence[str]) -> int:
    """兩份排名的位置差總和（只計算兩邊都有的 id）；0 代表排名完全相同。"""
    other_positions = {listing_id: i for i, listing_id in enumerate(other_ranking)}
    return sum(
        abs(i - other_positions[listing_id])
        for i, listing_id in enumerate(base_ranking)
        if listing_id in other_positions
    )


def scale_value(value: float, factor: float) -> float:
    """依情境倍率縮放數值（例如用電度數 × 1.5），結果 round(…, 1)。"""
    if factor < 0:
        raise ValueError(f"factor 不可為負數，收到 {factor}")
    return round(value * factor, 1)


def top_gap(costs: Mapping[str, float | None], ranking: Sequence[str]) -> float | None:
    """第 2 名與第 1 名的成本差（元/月）；不足兩名時為 None。"""
    if len(ranking) < 2:
        return None
    first, second = costs[ranking[0]], costs[ranking[1]]
    if first is None or second is None:
        return None
    return round(second - first, 1)
