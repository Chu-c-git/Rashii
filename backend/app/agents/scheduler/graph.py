"""行程管家 Agent 的 LangGraph 圖（自己的 State，見 scheduler/state.py；之後由主圖當子圖接入）。

    START → validate（格式錯 → END）→ interpret（看懂文字描述）
          → enrich（長期記憶、地址轉座標、查資料庫）
          → understand ─┬─ 缺資料 → ask_user（問使用者）→ enrich
                                            └─ plan ─┬─ 全部排得進 → recommend
                                                     └─ negotiate ─┬─ 財務精算反對 → plan
                                                                   ├─ 財務精算同意 → negotiate
                                                                   └─ 無需協商 → recommend
            recommend → confirm（停下來等使用者決定）─┬─ 選定方案 → finalize → END
                                                     ├─ 改了條件／房東回覆 → enrich（最多 3 次）
                                                     ├─ 看不懂房東回覆 → confirm（再問一次）
                                                     └─ 取消／放棄 → END

資料：
  - enrich 透過 RentalRepository 查 Supabase（SUPABASE_URL／SUPABASE_KEY；留空則略過）
  - enrich 用 Google Geocoding 把地址轉成座標；plan 的交通時間用 Google Routes API
    （GOOGLE_MAPS_API_KEY；留空則交通時間用估算值、地址需改提供座標）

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
from app.agents.scheduler.memory import PreferenceMemory
from app.agents.scheduler.node import (
    ask_user_node,
    confirm_node,
    enrich_node,
    finalize_node,
    interpret_node,
    negotiate_node,
    plan_node,
    recommend_node,
    route_after_confirm,
    route_after_negotiate,
    route_after_plan,
    route_after_understand,
    route_after_validate,
    understand_node,
    validate_node,
)
from app.agents.scheduler.state import SchedulerState
from app.agents.scheduler.tool_client import SchedulingTools
from app.data.repository import RentalRepository
from app.tools.maps import GoogleMapsClient


def build_scheduler_graph(
    checkpointer=None,
    tools: SchedulingTools | None = None,
    finance: FinanceReviewer | None = None,
    repo: RentalRepository | None = None,
    maps: GoogleMapsClient | None = None,
    memory: PreferenceMemory | None = None,
):
    """建立行程管家的圖。

    checkpointer：interrupt() 需要它才能暫停與恢復；作為主圖的子圖時沿用主圖的 checkpointer。
    tools／finance：指定排程工具與協商對象（測試用）；None 時排程工具依 .env 設定選擇 MCP 或本機版。
    repo：查物件資料用的資料庫（測試用）；None 時依 .env 設定連 Supabase，沒設定就略過。
    maps：地址轉座標用的 Google Maps 客戶端（測試用）；None 時依 .env 的金鑰建立。
    memory：長期記憶（測試用）；None 時用後端共用的記憶。
    """
    builder = StateGraph(SchedulerState)

    def plan(state: SchedulerState) -> dict:
        return plan_node(state, tools)

    def negotiate(state: SchedulerState) -> dict:
        return negotiate_node(state, finance)

    def enrich(state: SchedulerState) -> dict:
        return enrich_node(state, repo, maps, memory)

    def finalize(state: SchedulerState) -> dict:
        return finalize_node(state, memory)

    builder.add_node("validate", validate_node)
    builder.add_node("interpret", interpret_node)
    builder.add_node("enrich", enrich)
    builder.add_node("understand", understand_node)
    builder.add_node("ask_user", ask_user_node)
    builder.add_node("plan", plan)
    builder.add_node("negotiate", negotiate)
    builder.add_node("recommend", recommend_node)
    builder.add_node("confirm", confirm_node)
    builder.add_node("finalize", finalize)

    builder.add_edge(START, "validate")
    builder.add_conditional_edges(
        "validate", route_after_validate, {"interpret": "interpret", "end": END}
    )
    builder.add_edge("interpret", "enrich")
    builder.add_edge("enrich", "understand")
    builder.add_conditional_edges("understand", route_after_understand, ["ask_user", "plan"])
    builder.add_edge("ask_user", "enrich")
    builder.add_conditional_edges("plan", route_after_plan, ["recommend", "negotiate"])
    builder.add_conditional_edges(
        "negotiate", route_after_negotiate, ["plan", "negotiate", "recommend"]
    )
    builder.add_edge("recommend", "confirm")
    builder.add_conditional_edges(
        "confirm",
        route_after_confirm,
        {"finalize": "finalize", "understand": "enrich", "confirm": "confirm", "end": END},
    )
    builder.add_edge("finalize", END)

    return builder.compile(checkpointer=checkpointer)


# 給主圖當子圖使用：持久化沿用主圖的 checkpointer，所以這裡不帶
scheduler_graph = build_scheduler_graph()
