"""財務精算的單節點圖（開發用）：有自己的 State schema，Studio 才不會丟掉輸入。"""

from typing import Any

from langgraph.graph import END, START, StateGraph

from app.agents.finance.node import finance_node
from app.agents.state import FinanceResult


class FinanceState(FinanceResult, total=False):
    """財務精算圖的 State：輸出沿用 FinanceResult，輸入是 finance_node 讀的 key。

    不在 schema 的 key 會被 LangGraph 丟掉，所以輸入與輸出都要列在這裡。
    """

    # --- 多筆比較入口 ---
    listings: list[dict]  # 物件清單（欄位見 pipeline.ListingInput）
    tenant: dict  # 使用者資料（含 commute_address／commute_destination）
    assumptions: dict  # 覆寫假設值（見 pipeline.FinanceAssumptions）
    # --- 總控 State 的單筆入口 ---
    listing: Any  # Listing 或 dict
    location: list[float] | None  # [緯度, 經度]
    user_profile: dict | None
    asking_rent_ntd: int | None  # 開價（元/月）


def build_finance_graph():
    builder = StateGraph(FinanceState)
    builder.add_node("finance", finance_node)
    builder.add_edge(START, "finance")
    builder.add_edge("finance", END)
    return builder.compile()


finance_graph = build_finance_graph()
