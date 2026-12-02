"""2. 市場分析 Agent：找比較案例 → 推估租金區間（報告表 6）。"""

from datetime import date

from app.agents.state import Comparable, RentEstimate, RentState


def market_node(state: RentState) -> dict:
    """目前回傳假資料（mock），讓 Critic 迴圈能跑。

    TODO(練習 9)：接上 tools/real_estate.py
      - 讓 LLM 透過 tool calling 自行決定查詢條件（bind_tools）
      - 樣本不足時自主放寬半徑/時間/房型，並把理由寫進 query_log
      - 放寬到上限仍不足 → 標示「樣本不足」，不勉強估價
      - 被 Critic 退回時依 critic_notes 調整（例如排除屋齡差距過大的案例）
    """
    comparables = [
        Comparable(
            id="mock-1",
            source="實價登錄",
            rent=15000,
            area_ping=10.0,
            distance_m=320.0,
            deal_date=date(2026, 6, 1),
            building_age_years=25.0,
            adjusted_rent=15500,
            adjustment_notes=["裝潢較新 +3%"],
        ),
        Comparable(
            id="mock-2",
            source="591",
            rent=16500,
            area_ping=11.0,
            distance_m=450.0,
            deal_date=date(2026, 9, 15),
            building_age_years=18.0,
            adjusted_rent=16000,
            adjustment_notes=["刊登價高於成交價 -3%"],
        ),
    ]
    estimate = RentEstimate(
        low=14500,
        high=17000,
        point=15800,
        confidence=0.6,
        cited_features=["building_type", "renovation_level"],
        cited_comparables=[c.id for c in comparables],
        reasoning="（mock）以兩筆鄰近案例調整後租金平均推估",
    )
    return {
        "comparables": comparables,
        "estimate": estimate,
        "query_log": ["（mock）半徑 500m、近 12 個月、同房型"],
    }
