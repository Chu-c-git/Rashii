"""2. 市場分析 Agent：找比較案例 → 推估租金區間（報告表 5）。"""

from app.agents.state import RentState


def market_node(state: RentState) -> dict:
    """TODO(練習 2)：先回傳 mock 的 comparables / estimate，讓 Critic 迴圈能跑。

    TODO(練習 9)：接上 tools/real_estate.py
      - 讓 LLM 透過 tool calling 自行決定查詢條件（bind_tools）
      - 樣本不足時自主放寬半徑/時間/房型，並把理由寫進 query_log
      - 放寬到上限仍不足 → 標示「樣本不足」，不勉強估價
      - 被 Critic 退回時依 critic_notes 調整（例如排除屋齡差距過大的案例）
    """
    raise NotImplementedError("TODO(練習 2)")
