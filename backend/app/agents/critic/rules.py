"""Critic 的規則檢核：純函式，不呼叫 LLM，方便單元測試。

每條規則回傳 CriticIssue 清單（定義於 state.py）：
  - target：問題該由誰修正（"features" → 空間鑑識；"market" → 市場分析）
  - code：問題類型，被退回的 Agent 依代碼決定要做什麼
  - field / comparable_ids：有問題的特徵名稱或案例編號
  - message：給人看的說明
"""

from statistics import median

from app.agents.state import (
    Comparable,
    CriticIssue,
    FieldEvidence,
    PropertyFeatures,
    RentEstimate,
)

# 門檻值集中在這裡，之後做評估實驗（練習 11）時方便調整
MIN_FEATURE_CONFIDENCE = 0.5  # 被引用的特徵信心低於此值 → 退回空間鑑識
MIN_COMPARABLES = 5  # 比較案例少於此筆數 → 退回市場分析
MAX_RELATIVE_WIDTH = 0.30  # 區間寬度 ÷ 點估計 超過此值視為「區間很寬」
HIGH_CONFIDENCE = 0.70  # 區間很寬時，信心不應高於此值
# 離散度門檻依 stats.rent_comparables 校正（2026-12-12，12,657 筆）：
#   同房型、約 500m 網格、近 24 個月的案例，
# 正常案例偏離中位數的倍數 p90／p95／p99 為 租金 1.66／1.97／2.92、坪數 1.79／2.11／3.17。
# Critic 只要任一筆超過就退回，故取接近 p99 的值，避免正常估價被誤退回。
DISPERSION_RENT_RATIO = 3.0  # 案例租金高於中位數 ×3 或低於中位數 ÷3 → 視為離群
DISPERSION_AREA_RATIO = 3.0  # 案例坪數高於中位數 ×3 或低於中位數 ÷3 → 視為離群
# 房型分成兩類：整層住家 vs. 套房／雅房；兩類混在同一批比較案例裡就是離散度過高（#19 N6）
WHOLE_FLOOR_ROOM_TYPES = frozenset({"整層住家"})
MIN_COMPARABLES_FOR_DISPERSION = 3  # 少於此筆數無法判斷離散度（交給案例數量規則）


def check_cited_features(
    estimate: RentEstimate, features: PropertyFeatures | None
) -> list[CriticIssue]:
    """估價引用的特徵必須真實存在、有值，且信心足夠。"""
    issues: list[CriticIssue] = []
    for name in estimate.cited_features:
        evidence = getattr(features, name, None) if features is not None else None
        if not isinstance(evidence, FieldEvidence):
            # 引用了根本不存在的欄位 → 是市場分析的推理依據有問題
            issues.append(
                CriticIssue(
                    target="market",
                    code="unknown_feature",
                    field=name,
                    message=f"引用了不存在的特徵「{name}」，請改用實際有的特徵",
                )
            )
        elif evidence.value is None:
            issues.append(
                CriticIssue(
                    target="features",
                    code="missing_feature_value",
                    field=name,
                    message=f"特徵「{name}」沒有值，請重看照片判斷",
                )
            )
        elif evidence.confidence < MIN_FEATURE_CONFIDENCE:
            issues.append(
                CriticIssue(
                    target="features",
                    code="low_feature_confidence",
                    field=name,
                    message=(
                        f"特徵「{name}」信心只有 {evidence.confidence:.2f}"
                        f"（低於 {MIN_FEATURE_CONFIDENCE}），請重看照片確認"
                    ),
                )
            )
    return issues


def check_cited_comparables(
    estimate: RentEstimate, comparables: list[Comparable]
) -> list[CriticIssue]:
    """估價引用的比較案例必須真的在 comparables 裡。"""
    known_ids = {c.id for c in comparables}
    missing = [cid for cid in estimate.cited_comparables if cid not in known_ids]
    if missing:
        return [
            CriticIssue(
                target="market",
                code="unknown_comparable",
                comparable_ids=missing,
                message=f"引用了不存在的比較案例：{', '.join(missing)}",
            )
        ]
    return []


def check_comparable_count(comparables: list[Comparable]) -> list[CriticIssue]:
    """有效比較案例要足夠。"""
    if len(comparables) < MIN_COMPARABLES:
        return [
            CriticIssue(
                target="market",
                code="too_few_comparables",
                message=(
                    f"比較案例只有 {len(comparables)} 筆（至少 {MIN_COMPARABLES} 筆），"
                    "請放寬查詢條件，或標示樣本不足"
                ),
            )
        ]
    return []


def _outside(value: float, center: float, ratio: float) -> bool:
    """value 是否高於 center × ratio 或低於 center ÷ ratio。"""
    return value > center * ratio or value < center / ratio


def _room_type_outliers(comparables: list[Comparable]) -> list[str]:
    """整層住家與套房／雅房混在一起時，回傳少數那一類的案例 ID（數量相同時視整層住家為離群）。"""
    whole = [c.id for c in comparables if c.room_type in WHOLE_FLOOR_ROOM_TYPES]
    small = [c.id for c in comparables if c.room_type and c.room_type not in WHOLE_FLOOR_ROOM_TYPES]
    if not whole or not small:
        return []
    return small if len(small) < len(whole) else whole


def check_dispersion(comparables: list[Comparable]) -> list[CriticIssue]:
    """比較案例彼此差異過大 → 估價區間失真，退回市場分析收緊條件。

    兩種情況（任一成立即算）：
      1. 房型混雜：整層住家與套房／雅房混在一起（主要抓法，不靠門檻）
      2. 數字極端：租金（優先用調整後租金）或坪數偏離中位數超過門檻（保底）
    用中位數而非平均，避免離群值本身把基準拉偏。
    """
    if len(comparables) < MIN_COMPARABLES_FOR_DISPERSION:
        return []

    room_outliers = set(_room_type_outliers(comparables))

    rents = {c.id: float(c.adjusted_rent or c.rent) for c in comparables}
    areas = {c.id: c.area_ping for c in comparables if c.area_ping}
    rent_center = median(rents.values())
    area_center = median(areas.values()) if len(areas) >= MIN_COMPARABLES_FOR_DISPERSION else None
    number_outliers = {
        c.id
        for c in comparables
        if _outside(rents[c.id], rent_center, DISPERSION_RENT_RATIO)
        or (
            area_center is not None
            and c.id in areas
            and _outside(areas[c.id], area_center, DISPERSION_AREA_RATIO)
        )
    }

    outliers = [c.id for c in comparables if c.id in room_outliers or c.id in number_outliers]
    if not outliers:
        return []
    reason = (
        "與其他案例房型不同（整層住家與套房／雅房混雜）"
        if room_outliers
        else f"租金或坪數與其他案例差距超過 {DISPERSION_RENT_RATIO:g} 倍"
    )
    return [
        CriticIssue(
            target="market",
            code="high_dispersion",
            comparable_ids=outliers,
            message=(
                f"比較案例差異過大：{', '.join(outliers)} {reason}"
                f"（租金中位數 {rent_center:,.0f} 元/月），請鎖定房型並排除離群案例後重新估價"
            ),
        )
    ]


def check_price_order(estimate: RentEstimate) -> list[CriticIssue]:
    """必須 下限 ≤ 點估計 ≤ 上限。"""
    if not (estimate.low <= estimate.point <= estimate.high):
        return [
            CriticIssue(
                target="market",
                code="price_order",
                message=(
                    f"價格順序錯誤：下限 {estimate.low}、點估計 {estimate.point}、"
                    f"上限 {estimate.high}（元/月），應為 下限 ≤ 點估計 ≤ 上限"
                ),
            )
        ]
    return []


def check_width_vs_confidence(estimate: RentEstimate) -> list[CriticIssue]:
    """區間很寬時，信心不應很高。"""
    if estimate.point <= 0:
        return []  # 避免除以 0
    relative_width = (estimate.high - estimate.low) / estimate.point
    if relative_width > MAX_RELATIVE_WIDTH and estimate.confidence >= HIGH_CONFIDENCE:
        return [
            CriticIssue(
                target="market",
                code="width_confidence_mismatch",
                message=(
                    f"區間寬度為點估計的 {relative_width:.0%}，信心卻有 "
                    f"{estimate.confidence:.2f}，請收斂區間或調低信心"
                ),
            )
        ]
    return []


def run_all_checks(
    estimate: RentEstimate,
    features: PropertyFeatures | None,
    comparables: list[Comparable],
) -> list[CriticIssue]:
    """執行全部規則，回傳所有問題。"""
    return [
        *check_cited_features(estimate, features),
        *check_cited_comparables(estimate, comparables),
        *check_comparable_count(comparables),
        *check_dispersion(comparables),
        *check_price_order(estimate),
        *check_width_vs_confidence(estimate),
    ]
