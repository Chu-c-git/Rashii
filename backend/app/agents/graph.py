"""估價主圖。目前只接了 mock 的空間鑑識節點，讓整個系統先能跑起來。

TODO(練習 2)：串成報告圖 3 的流程
    START → spatial → market → critic ─┬─ approve / 達上限 → END
                                       ├─ redo_features → spatial
                                       └─ redo_market   → market
  - add_node 加入 market、critic
  - add_conditional_edges("critic", route_after_critic, [...])
  - 用 `uv run langgraph dev` 打開 LangGraph Studio 檢查圖長得對不對

TODO(練習 10)：傳入 checkpointer（先用 MemorySaver），才能使用 interrupt() 讓使用者補照
"""

from langgraph.graph import END, START, StateGraph

from app.agents.spatial.node import spatial_node
from app.agents.state import RentState


def build_graph(checkpointer=None):
    builder = StateGraph(RentState)

    builder.add_node("spatial", spatial_node)

    builder.add_edge(START, "spatial")
    builder.add_edge("spatial", END)

    return builder.compile(checkpointer=checkpointer)


graph = build_graph()
