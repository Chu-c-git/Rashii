"""總控主圖：串起七個 Agent（規劃書圖 3），也是系統對外唯一的 A2A 入口。

    START → dispatcher ─┬─ 有照片 → estimate（估價主圖：spatial → market → critic 迴圈）
                        └─ 沒照片 ─┐
            estimate ──────────────┴→ finance ∥ scheduler（依 task_plan 平行執行）→ report
    report ─┬─ 有可補齊的缺口且未超過上限 → 退回 estimate / finance / scheduler 重跑
            └─ 否則 → END

原則：
  - 中間五個 Agent（spatial、market、critic、scheduler、finance）的程式不改，
    這裡只用轉接節點把總控 State 轉成它們的輸入、把輸出包回來
  - 系統內部直接呼叫；A2A 只用在這張圖的最外層（langgraph.json 的 rashii）
"""

from collections.abc import Callable
from functools import partial

from langgraph.graph import END, START, StateGraph

from app.agents.dispatcher.node import dispatcher_node
from app.agents.finance.node import finance_node
from app.agents.graph import graph as estimate_graph
from app.agents.reporter.checks import field_of
from app.agents.reporter.node import reporter_node
from app.agents.scheduler.graph import scheduler_graph
from app.agents.scheduler.request_check import check_schedule_request
from app.agents.state import RentState, SupervisorState
from app.tools.maps import GoogleMapsClient

PARALLEL_TASKS = ("finance", "scheduler")
RENT_KEYS = tuple(RentState.__annotations__)
# RentState 中用 operator.add 累積的欄位：子圖回傳的是完整清單，要扣掉已有的部分再交回總控圖
ACCUMULATED_KEYS = ("query_log", "critic_history")
SCHEDULE_KEYS = ("status", "recommendation", "landlord_drafts", "agent_messages", "itinerary")


def make_estimate_node(subgraph) -> Callable:
    """把估價主圖包成節點：只傳 RentState 的欄位進去，累積欄位只交回新增的部分。"""

    def estimate(state: SupervisorState, config) -> dict:
        sub_input = {k: state[k] for k in RENT_KEYS if k in state}
        # 補照後重估是新的一次審查：清掉上一輪的退回次數、意見與判決，
        # 否則 Critic 會沿用舊的 revision_count 直接 escalate，或拿上次的問題數判斷「有沒有改善」
        sub_input["critic_issue_count"] = None
        sub_input["revision_count"] = 0
        sub_input["critic_notes"] = []
        sub_input["critic_feedback"] = []
        sub_input["critic_verdict"] = None
        result = subgraph.invoke(sub_input, config)
        out = {k: result[k] for k in RENT_KEYS if k in result and k not in ACCUMULATED_KEYS}
        for key in ACCUMULATED_KEYS:
            before = len(state.get(key) or [])
            out[key] = list(result.get(key) or [])[before:]
        return out

    return estimate


def make_finance_node(run: Callable) -> Callable:
    """財務精算轉接節點。尚未實作時回傳 None，由報告彙整列為待確認。"""

    def finance(state: SupervisorState) -> dict:
        try:
            result = run(state)
        except NotImplementedError:
            return {"finance_result": None}
        return {"finance_result": result}

    return finance


def listing_candidate(state: SupervisorState) -> dict:
    """把這次分析的物件轉成行程管家的 CandidateInput。"""
    listing = state.get("listing")
    estimate = state.get("estimate")
    source_id = field_of(listing, "source_id")
    address = field_of(listing, "address")
    candidate = {"listing_id": source_id or "this-listing"}
    optional = {
        # 照片入口沒有 591 編號：名稱用地址，沒有地址就叫「本物件」，不顯示內部代號 this-listing
        "title": address or (None if source_id else "本物件"),
        "address": address,
        "location": state.get("location"),
        "asking_rent_ntd": field_of(listing, "rent_ntd"),
        "estimated_rent_ntd": field_of(estimate, "point"),
    }
    candidate.update({k: v for k, v in optional.items() if v is not None})
    return candidate


def schedule_input(state: SupervisorState) -> dict:
    """組出行程管家的輸入：本物件 + 使用者另外列的候選物件 + 限制條件。"""
    request = dict(state.get("schedule_request") or {})
    this = listing_candidate(state)
    others = []
    for c in request.get("candidates") or []:
        if c.get("listing_id") == this["listing_id"]:
            this = {**this, **c}  # 使用者提供的值優先
        else:
            others.append(c)
    request["candidates"] = [this, *others]
    request.setdefault("constraints", {})
    return request


def make_scheduler_node(subgraph) -> Callable:
    """行程管家轉接節點。子圖的 interrupt 由總控圖的 checkpointer 處理。"""

    def scheduler(state: SupervisorState, config) -> dict:
        request, errors = check_schedule_request(state.get("schedule_request"))
        if errors:  # 格式錯：不執行行程管家，依 state.py 約定回報給報告彙整
            return {"schedule_result": {"status": "invalid_request", "errors": errors}}
        result = subgraph.invoke(schedule_input({**state, "schedule_request": request}), config)
        return {"schedule_result": {k: result[k] for k in SCHEDULE_KEYS if k in result}}

    return scheduler


def parallel_tasks(state: SupervisorState) -> list[str]:
    plan = state.get("task_plan") or []
    return [t for t in PARALLEL_TASKS if t in plan] or ["report"]


def route_after_dispatcher(state: SupervisorState) -> list[str]:
    if "estimate" in (state.get("task_plan") or []):
        return ["estimate"]
    return parallel_tasks(state)


def route_after_report(state: SupervisorState) -> list[str] | str:
    """有退回需求就送回對應 Agent；重跑估價時，財務與行程會跟著重跑，所以只送 estimate。"""
    agents = [r["agent"] for r in state.get("rerun_requests") or []]
    if not agents:
        return END
    if "estimate" in agents:
        return ["estimate"]
    return [a for a in PARALLEL_TASKS if a in agents]


def build_supervisor_graph(
    checkpointer=None,
    estimate=None,
    finance: Callable | None = None,
    scheduler=None,
    maps: GoogleMapsClient | None = None,
):
    """建立總控主圖。

    estimate／scheduler：子圖（測試可換成替身）；finance：財務精算節點函式；
    maps：任務分派與財務通勤地址轉座標用的地圖客戶端，None 時依 .env 建立。
    checkpointer：interrupt() 需要它；用 langgraph dev / Agent Server 時由伺服器提供。
    """
    builder = StateGraph(SupervisorState)

    def dispatcher(state: SupervisorState) -> dict:
        return dispatcher_node(state, maps)

    builder.add_node("dispatcher", dispatcher)
    builder.add_node("estimate", make_estimate_node(estimate or estimate_graph))
    builder.add_node("finance", make_finance_node(finance or partial(finance_node, maps=maps)))
    builder.add_node("scheduler", make_scheduler_node(scheduler or scheduler_graph))
    builder.add_node("report", reporter_node)

    builder.add_edge(START, "dispatcher")
    builder.add_conditional_edges(
        "dispatcher", route_after_dispatcher, ["estimate", "finance", "scheduler", "report"]
    )
    builder.add_conditional_edges("estimate", parallel_tasks, ["finance", "scheduler", "report"])
    builder.add_edge("finance", "report")
    builder.add_edge("scheduler", "report")
    builder.add_conditional_edges(
        "report", route_after_report, ["estimate", "finance", "scheduler", END]
    )

    return builder.compile(checkpointer=checkpointer)


graph = build_supervisor_graph()
