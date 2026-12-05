"""估價主圖（報告圖 3 的估價迴圈）。

    START → spatial → market → critic ─┬─ approve / 達上限 → END
                                       ├─ redo_features → spatial
                                       └─ redo_market   → market

可用 `uv run langgraph dev` 打開 LangGraph Studio 檢查圖的形狀。

TODO(練習 10)：傳入 checkpointer（先用 MemorySaver），才能使用 interrupt() 讓使用者補照
"""

from langgraph.graph import END, START, StateGraph

from app.agents.critic.node import critic_node, route_after_critic
from app.agents.market.graph import market_graph
from app.agents.spatial.node import spatial_node
from app.agents.state import RentState


def build_graph(checkpointer=None, market=None):
    builder = StateGraph(RentState)

    builder.add_node("spatial", spatial_node)
    builder.add_node("market", market or market_graph)
    builder.add_node("critic", critic_node)

    builder.add_edge(START, "spatial")
    builder.add_edge("spatial", "market")
    builder.add_edge("market", "critic")
    builder.add_conditional_edges("critic", route_after_critic, ["spatial", "market", END])

    return builder.compile(checkpointer=checkpointer)


graph = build_graph()
