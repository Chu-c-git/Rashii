"""Critic 的規則檢核：純函式，不呼叫 LLM，方便單元測試。

每條規則回傳 Issue 清單；Issue.target 表示問題該由誰修正（歸因）：
  - "features"：特徵有問題 → 退回空間鑑識
  - "market"：比較案例或估價有問題 → 退回市場分析
"""

from dataclasses import dataclass
from typing import Literal

from app.agents.state import Comparable, FieldEvidence, PropertyFeatures, RentEstimate

# 門檻值集中在這裡，之後做評估實驗（練習 11）時方便調整
MIN_FEATURE_CONFIDENCE = 0.5  # 被引用的特徵信心低於此值 → 退回空間鑑識
MIN_COMPARABLES = 5  # 比較案例少於此筆數 → 退回市場分析
MAX_RELATIVE_WIDTH = 0.30  # 區間寬度 ÷ 點估計 超過此值視為「區間很寬」
HIGH_CONFIDENCE = 0.70  # 區間很寬時，信心不應高於此值


@dataclass(frozen=True)
class Issue:
    target: Literal["features", "market"]
    message: str


def check_cited_features(estimate: RentEstimate, features: PropertyFeatures | None) -> list[Issue]:
    """估價引用的特徵必須真實存在、有值，且信心足夠。"""
    issues: list[Issue] = []
    for name in estimate.cited_features:
        evidence = getattr(features, name, None) if features is not None else None
        if not isinstance(evidence, FieldEvidence):
            # 引用了根本不存在的欄位 → 是市場分析的推理依據有問題
            issues.append(Issue("market", f"引用了不存在的特徵「{name}」，請改用實際有的特徵"))
        elif evidence.value is None:
            issues.append(Issue("features", f"特徵「{name}」沒有值，請重看照片判斷"))
        elif evidence.confidence < MIN_FEATURE_CONFIDENCE:
            issues.append(
                Issue(
                    "features",
                    f"特徵「{name}」信心只有 {evidence.confidence:.2f}"
                    f"（低於 {MIN_FEATURE_CONFIDENCE}），請重看照片確認",
                )
            )
    return issues


def check_cited_comparables(estimate: RentEstimate, comparables: list[Comparable]) -> list[Issue]:
    """估價引用的比較案例必須真的在 comparables 裡。"""
    known_ids = {c.id for c in comparables}
    missing = [cid for cid in estimate.cited_comparables if cid not in known_ids]
    if missing:
        return [Issue("market", f"引用了不存在的比較案例：{', '.join(missing)}")]
    return []


def check_comparable_count(comparables: list[Comparable]) -> list[Issue]:
    """有效比較案例要足夠。"""
    if len(comparables) < MIN_COMPARABLES:
        return [
            Issue(
                "market",
                f"比較案例只有 {len(comparables)} 筆（至少 {MIN_COMPARABLES} 筆），"
                "請放寬查詢條件，或標示樣本不足",
            )
        ]
    return []


def check_price_order(estimate: RentEstimate) -> list[Issue]:
    """必須 下限 ≤ 點估計 ≤ 上限。"""
    if not (estimate.low <= estimate.point <= estimate.high):
        return [
            Issue(
                "market",
                f"價格順序錯誤：下限 {estimate.low}、點估計 {estimate.point}、"
                f"上限 {estimate.high}（元/月），應為 下限 ≤ 點估計 ≤ 上限",
            )
        ]
    return []


def check_width_vs_confidence(estimate: RentEstimate) -> list[Issue]:
    """區間很寬時，信心不應很高。"""
    if estimate.point <= 0:
        return []  # 交給 check_price_order 之外的資料檢查，這裡避免除以 0
    relative_width = (estimate.high - estimate.low) / estimate.point
    if relative_width > MAX_RELATIVE_WIDTH and estimate.confidence >= HIGH_CONFIDENCE:
        return [
            Issue(
                "market",
                f"區間寬度為點估計的 {relative_width:.0%}，信心卻有 {estimate.confidence:.2f}，"
                "請收斂區間或調低信心",
            )
        ]
    return []


def run_all_checks(
    estimate: RentEstimate,
    features: PropertyFeatures | None,
    comparables: list[Comparable],
) -> list[Issue]:
    """執行全部規則，回傳所有問題。"""
    return [
        *check_cited_features(estimate, features),
        *check_cited_comparables(estimate, comparables),
        *check_comparable_count(comparables),
        *check_price_order(estimate),
        *check_width_vs_confidence(estimate),
    ]
