"""行程管家 Agent 的 LangGraph 圖（獨立於估價主圖，見 scheduler/state.py）。

    START → understand ─┬─ 缺資料 → ask_user（停下來問使用者）→ understand
                        └─ plan ─┬─ 全部排得進 → recommend
                                 └─ negotiate ─┬─ 財務精算反對 → plan（保護該物件後重排）
                                               ├─ 財務精算同意 → negotiate（檢查下一個）
                                               └─ 無需協商 → recommend
            recommend → confirm（停下來等使用者決定）─┬─ 選定方案 → finalize → END
                                                     ├─ 改了條件 → understand（最多 3 次）
                                                     └─ 取消／放棄 → END

用法：
    graph = build_scheduler_graph(InMemorySaver())
    config = {"configurable": {"thread_id": "某次看房規劃的 id"}}
    result = graph.invoke({"candidates": [...], "constraints": {...}}, config)
    result["__interrupt__"]  # 停下來時，這裡是要問使用者的內容
    graph.invoke(Command(resume={"choice": "recommended"}), config)  # 使用者回覆後繼續
"""

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph

from app.agents.scheduler.node import (
    ask_user_node,
    confirm_node,
    finalize_node,
    negotiate_node,
    plan_node,
    recommend_node,
    route_after_confirm,
    route_after_negotiate,
    route_after_plan,
    route_after_understand,
    understand_node,
)
from app.agents.scheduler.state import SchedulerState


def build_scheduler_graph(checkpointer=None):
    """interrupt() 需要 checkpointer 才能暫停與恢復；沒傳入時用記憶體版。"""
    builder = StateGraph(SchedulerState)

    builder.add_node("understand", understand_node)
    builder.add_node("ask_user", ask_user_node)
    builder.add_node("plan", plan_node)
    builder.add_node("negotiate", negotiate_node)
    builder.add_node("recommend", recommend_node)
    builder.add_node("confirm", confirm_node)
    builder.add_node("finalize", finalize_node)

    builder.add_edge(START, "understand")
    builder.add_conditional_edges("understand", route_after_understand, ["ask_user", "plan"])
    builder.add_edge("ask_user", "understand")
    builder.add_conditional_edges("plan", route_after_plan, ["recommend", "negotiate"])
    builder.add_conditional_edges(
        "negotiate", route_after_negotiate, ["plan", "negotiate", "recommend"]
    )
    builder.add_edge("recommend", "confirm")
    builder.add_conditional_edges(
        "confirm",
        route_after_confirm,
        {"finalize": "finalize", "understand": "understand", "end": END},
    )
    builder.add_edge("finalize", END)

    return builder.compile(checkpointer=checkpointer or InMemorySaver())


scheduler_graph = build_scheduler_graph()
