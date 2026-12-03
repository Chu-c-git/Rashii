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
    # (id, 來源, 租金, 坪數, 距離 m, 日期, 屋齡, 調整後租金, 調整理由)
    rows = [
        ("mock-1", "實價登錄", 15000, 10.0, 320.0, date(2026, 6, 1), 25.0, 15500, "裝潢較新 +3%"),
        ("mock-2", "591", 16500, 11.0, 450.0, date(2026, 9, 15), 18.0, 16000, "刊登價 -3%"),
        ("mock-3", "實價登錄", 15800, 10.5, 380.0, date(2026, 3, 20), 22.0, 15800, "條件相近"),
        ("mock-4", "實價登錄", 14800, 9.5, 480.0, date(2025, 12, 5), 30.0, 15400, "坪數較小 +4%"),
        ("mock-5", "591", 17000, 12.0, 410.0, date(2026, 10, 2), 15.0, 16200, "刊登價 -5%"),
    ]
    comparables = [
        Comparable(
            id=cid,
            source=source,
            rent=rent,
            area_ping=area,
            distance_m=dist,
            deal_date=deal_date,
            building_age_years=age,
            adjusted_rent=adjusted,
            adjustment_notes=[note],
        )
        for cid, source, rent, area, dist, deal_date, age, adjusted, note in rows
    ]
    estimate = RentEstimate(
        low=14500,
        high=17000,
        point=15800,
        confidence=0.6,
        cited_features=["building_type", "renovation_level"],
        cited_comparables=[c.id for c in comparables],
        reasoning="（mock）以五筆鄰近案例調整後租金推估",
    )
    return {
        "comparables": comparables,
        "estimate": estimate,
        "query_log": ["（mock）半徑 500m、近 12 個月、同房型"],
    }
