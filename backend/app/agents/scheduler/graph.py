"""行程管家 Agent 的 LangGraph 圖（獨立於估價主圖，見 scheduler/state.py）。

    START → understand ─┬─ 缺資料 → ask_user（停下來問使用者）→ understand
                                            └─ plan ─┬─ 全部排得進 → recommend
                                                     └─ negotiate ─┬─ 財務精算反對 → plan
                                                                   ├─ 財務精算同意 → negotiate
                                                                   └─ 無需協商 → recommend
            recommend → confirm（停下來等使用者決定）─┬─ 選定方案 → finalize → END
                                                     ├─ 改了條件 → understand（最多 3 次）
                                                     └─ 取消／放棄 → END

協定：
  - plan 透過 MCP 呼叫全組共用的 rashii-tools server（MCP_URL；留空則在本機直接呼叫）
  - negotiate 在系統內部直接呼叫財務精算 Agent；A2A 只用在整個系統的最外層（對外的入口）

用法（程式內）：
    graph = build_scheduler_graph(InMemorySaver())
    config = {"configurable": {"thread_id": "某次看房規劃的 id"}}
    result = graph.invoke({"candidates": [...], "constraints": {...}}, config)
    result["__interrupt__"]  # 停下來時，這裡是要問使用者的內容
    graph.invoke(Command(resume={"choice": "recommended"}), config)  # 使用者回覆後繼續
"""

from langgraph.graph import END, START, StateGraph

from app.agents.scheduler.finance_channel import FinanceReviewer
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
from app.agents.scheduler.tool_client import SchedulingTools


def build_scheduler_graph(
    checkpointer=None,
    tools: SchedulingTools | None = None,
    finance: FinanceReviewer | None = None,
):
    """建立行程管家的圖。

    checkpointer：interrupt() 需要它才能暫停與恢復；作為主圖的子圖時沿用主圖的 checkpointer。
    tools／finance：指定排程工具與協商對象（測試用）；None 時排程工具依 .env 設定選擇 MCP 或本機版。
    """
    builder = StateGraph(SchedulerState)

    def plan(state: SchedulerState) -> dict:
        return plan_node(state, tools)

    def negotiate(state: SchedulerState) -> dict:
        return negotiate_node(state, finance)

    builder.add_node("understand", understand_node)
    builder.add_node("ask_user", ask_user_node)
    builder.add_node("plan", plan)
    builder.add_node("negotiate", negotiate)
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

    return builder.compile(checkpointer=checkpointer)


# 給主圖當子圖使用：持久化沿用主圖的 checkpointer，所以這裡不帶
scheduler_graph = build_scheduler_graph()
