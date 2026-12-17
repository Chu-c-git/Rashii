"""開發用：每個 Agent 各自包成一張單節點的圖，註冊到 langgraph.json，
讓組員在 LangGraph Studio 單獨測試自己 Agent 的 input / output。

不參與正式流程；正式流程是 supervisor/graph.py（總控主圖），估價主線在 graph.py。
任務分派與報告彙整會用 interrupt()，Studio 會自動提供 checkpointer。
"""

from collections.abc import Callable
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from app.agents.critic.node import critic_node
from app.agents.dispatcher.node import dispatcher_node
from app.agents.finance.graph import finance_graph as _finance_graph
from app.agents.finance.node import finance_node
from app.agents.market.graph import market_graph  # 市場分析本身已是 8 節點子圖
from app.agents.reporter.node import reporter_node
from app.agents.scheduler.graph import scheduler_graph  # 行程管家本身已是完整的圖
from app.agents.spatial.node import spatial_node
from app.agents.state import RentState, SupervisorState


class FinanceDevState(TypedDict, total=False):
    listings: list[dict[str, Any]]
    tenant: dict[str, Any]
    assumptions: dict[str, Any]
    listing: Any
    user_profile: dict[str, Any]
    location: Any
    finance_results: list[dict[str, Any]]
    monthly_cost: dict[str, Any] | None
    ranking: list[dict[str, Any]]
    finance_ranking: list[dict[str, Any]]
    finance_unranked: list[dict[str, Any]]
    finance_questions_for_landlord: list[dict[str, Any]]
    finance_questions_for_tenant: list[dict[str, Any]]
    finance_sensitivity: dict[str, Any]
    finance_notes: list[str]


def single_node_graph(name: str, node: Callable, state_schema=RentState):
    """把單一節點包成 START → node → END 的圖。"""
    builder = StateGraph(state_schema)
    builder.add_node(name, node)
    builder.add_edge(START, name)
    builder.add_edge(name, END)
    return builder.compile()


dispatcher_graph = single_node_graph("dispatcher", dispatcher_node, SupervisorState)
spatial_graph = single_node_graph("spatial", spatial_node)
critic_graph = single_node_graph("critic", critic_node)
finance_graph = _finance_graph or single_node_graph("finance", finance_node, FinanceDevState)
reporter_graph = single_node_graph("report", reporter_node, SupervisorState)

__all__ = [
    "critic_graph",
    "dispatcher_graph",
    "finance_graph",
    "market_graph",
    "reporter_graph",
    "scheduler_graph",
    "spatial_graph",
]
