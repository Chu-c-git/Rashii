"""行程管家（看房日程規劃）的 API。

流程（前端照這兩支呼叫即可）：
  1. POST /api/schedule
       送出候選物件與條件 → 回傳 thread_id 與目前狀態
  2. POST /api/schedule/{thread_id}/resume
       使用者回覆後接續同一次規劃 → 回傳新的狀態
  status 為 need_info／awaiting_confirmation 時代表行程管家停下來等使用者（interrupt），
  其餘狀態（done／cancelled／gave_up）代表這次規劃已結束。

注意：目前用記憶體保存進行中的規劃（InMemorySaver），後端重新啟動後 thread_id 會失效。
之後行程管家併入主圖時，入口可能改成全系統共用，但回傳格式維持不變。
"""

from functools import lru_cache
from typing import Annotated, Any, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.agents.scheduler.graph import build_scheduler_graph
from app.tools.route_solver import minute_to_hhmm

router = APIRouter(prefix="/schedule", tags=["schedule"])

Status = Literal[
    "invalid_request", "need_info", "awaiting_confirmation", "done", "cancelled", "gave_up"
]
Choice = Literal["recommended", "base", "taxi", "drop", "reschedule", "split_days"]


# ---------- 請求 ----------


class CandidateIn(BaseModel):
    """一間候選物件。只給 listing_id（591 物件編號）時，行程管家會自己查位置、房型與租金。"""

    listing_id: str
    title: str | None = None
    location: list[float] | None = Field(
        None, min_length=2, max_length=2, description="[緯度, 經度]"
    )
    address: str | None = Field(None, description="地址；沒有座標時由行程管家換算")
    room_type: str | None = Field(None, description="套房／獨立套房／雅房／分租套房／整層住家")
    availability_text: str | None = Field(None, description="房東說的可看時間，例：週六下午都可以")
    window: list[str] | None = Field(None, description='已確定的可看時段 ["13:00", "18:00"]')
    appointment: str | None = Field(None, description="已和房東約好的時間 HH:MM")
    must_see: bool = False
    asking_rent_ntd: int | None = Field(None, description="開價（元/月）")
    estimated_rent_ntd: int | None = Field(None, description="市場分析估價（元/月）")
    monthly_cost_ntd: int | None = Field(None, description="財務精算的每月真實居住成本（元）")


class ConstraintsIn(BaseModel):
    start_location: list[float] | None = Field(
        None, min_length=2, max_length=2, description="出發地 [緯度, 經度]"
    )
    start_address: str | None = Field(None, description="出發地地址；沒有座標時由行程管家換算")
    date: str | None = Field(None, description="看房日期 YYYY-MM-DD；有填時大眾運輸依當天班次估算")
    available_from: str | None = Field(None, description="當天最早可以開始看房的時間 HH:MM")
    available_until: str | None = Field(None, description="當天最晚看到幾點 HH:MM")
    mode: Literal["transit", "driving", "walking", "bicycling"] | None = None
    allow_taxi: bool | None = None
    allow_split_days: bool | None = Field(None, description="能不能改天再看")
    hourly_wage_ntd: float | None = Field(None, description="時薪（元/小時），換算時間成本用")


class ScheduleRequest(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "constraints": {
                        "start_address": "臺北市文山區指南路二段64號",
                        "date": "2026-11-28",
                        "available_from": "13:00",
                        "available_until": "18:00",
                    },
                    "candidates": [{"listing_id": "108"}],
                    "message": "想從政大出發，五點前要結束，不想搭計程車",
                    "user_id": "demo-user",
                }
            ]
        }
    )

    candidates: list[CandidateIn] = Field(min_length=1)
    constraints: ConstraintsIn = Field(default_factory=ConstraintsIn)
    message: str | None = Field(
        None, description="用文字描述需求（選填），行程管家會看懂並轉成條件；欄位已填的優先"
    )
    user_id: str | None = Field(
        None, description="使用者代號（選填）；有提供時會記住時薪、出發地等偏好，下次自動沿用"
    )


class LandlordReplyIn(BaseModel):
    listing_id: str
    text: str = Field(min_length=1, description="房東的回覆原文，例：改三點半可以嗎？")


class ResumeRequest(BaseModel):
    """使用者的回覆，依目前狀態擇一填寫：

    - need_info：candidates／constraints 補上缺的欄位，例 {"candidates": {"A": {"address": "..."}}}
    - awaiting_confirmation：choice 採用某個方案；或 updates 改條件（例如房東回覆新時間），
      例 {"updates": {"B": {"appointment": "14:30"}}}；或 landlord_reply 直接貼上房東的回覆，
      由行程管家看懂後重新規劃；或 cancel: true 取消
    """

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {"choice": "recommended"},
                {"updates": {"108": {"appointment": "14:30"}}},
                {"cancel": True},
                {"landlord_reply": {"listing_id": "108", "text": "改三點半可以嗎？"}},
                {"candidates": {"108": {"address": "臺北市文山區景文街"}}},
            ]
        }
    )

    choice: Choice | None = None
    landlord_reply: LandlordReplyIn | None = None
    updates: dict[str, dict[str, Any]] | None = None
    cancel: bool | None = None
    candidates: dict[str, dict[str, Any]] | None = None
    constraints: dict[str, Any] | None = None

    @model_validator(mode="after")
    def _one_kind_of_reply(self):
        given = self.model_dump(exclude_none=True)
        if not given:
            raise ValueError("請至少填寫一個欄位")
        # 補資料（candidates／constraints）可以一起送；確認階段的 choice／updates／cancel 只能擇一
        actions = [k for k in ("choice", "updates", "landlord_reply", "cancel") if k in given]
        if len(actions) > 1 or (actions and {"candidates", "constraints"} & set(given)):
            raise ValueError("一次只能做一件事：採用方案、改條件、房東回覆、取消、補資料 擇一")
        return self


# ---------- 回應 ----------


class RouteStop(BaseModel):
    """推薦方案中的一站，給地圖與時間軸使用。"""

    day: int = Field(description="第幾天（改天再看的方案會有第 2 天）")
    listing_id: str
    title: str
    lat: float
    lng: float
    arrival: str = Field(description="開始看房時間 HH:MM")
    leave: str = Field(description="看完離開時間 HH:MM")


class TraceStepOut(BaseModel):
    node: str = Field(description="流程節點名稱")
    stage: str = Field(description="感知／規劃／協商／反思／人機協作／行動")
    detail: str = Field(description="這一步做了什麼判斷")


class ScheduleResponse(BaseModel):
    thread_id: str
    status: Status
    notice: str | None = Field(None, description="需要使用者注意的提示，例如看不懂房東的回覆")
    errors: list[str] = Field(
        default_factory=list, description="invalid_request 時：哪些欄位格式不對、該怎麼改"
    )
    trace: list[TraceStepOut] = Field(
        default_factory=list, description="行程管家每一步的判斷（Agent 的思考過程）"
    )
    questions: list[str] = Field(default_factory=list, description="need_info 時要問使用者的問題")
    assumptions: list[str] = Field(default_factory=list, description="行程管家自行推估的項目")
    start: list[float] | None = Field(None, description="出發地 [緯度, 經度]")
    route: list[RouteStop] = Field(default_factory=list, description="推薦方案的看房順序")
    recommendation: dict[str, Any] | None = Field(None, description="推薦方案：summary、cost 等")
    alternatives: list[dict[str, Any]] = Field(default_factory=list, description="替代方案與代價")
    landlord_drafts: list[dict[str, Any]] = Field(
        default_factory=list, description="給房東的訊息草稿 [{listing_id, text}]"
    )
    agent_messages: list[dict[str, Any]] = Field(
        default_factory=list, description="與財務精算 Agent 的協商紀錄"
    )
    itinerary: list[dict[str, Any]] = Field(default_factory=list, description="done 時的行程表")
    ics: str | None = Field(None, description="done 時的行事曆檔內容（有提供日期才有）")


@lru_cache
def get_schedule_graph():
    """整個後端共用一張行程管家的圖；InMemorySaver 讓 interrupt 可以跨請求暫停與恢復。"""
    return build_scheduler_graph(InMemorySaver())


SchedulerGraph = Annotated[Any, Depends(get_schedule_graph)]


def _route(values: dict, recommendation: dict) -> list[RouteStop]:
    visits = {v["listing_id"]: v for v in values.get("visits") or []}
    titles = {c["listing_id"]: c.get("title") or c["listing_id"] for c in values["candidates"]}
    stops = []
    days = ((1, recommendation.get("schedule")), (2, recommendation.get("second_day")))
    for day, schedule in days:
        for lid in (schedule or {}).get("order", []):
            visit = visits[lid]
            start = schedule["arrival"][lid]
            lat, lng = visit["location"]
            stops.append(
                RouteStop(
                    day=day,
                    listing_id=lid,
                    title=titles.get(lid, lid),
                    lat=lat,
                    lng=lng,
                    arrival=minute_to_hhmm(start),
                    leave=minute_to_hhmm(start + visit["duration"]),
                )
            )
    return stops


def _respond(graph, thread_id: str, result: dict) -> ScheduleResponse:
    values = graph.get_state({"configurable": {"thread_id": thread_id}}).values
    start = (values.get("constraints") or {}).get("start_location")
    trace = values.get("trace") or []
    if "__interrupt__" not in result:
        return ScheduleResponse(
            thread_id=thread_id,
            status=result.get("status", "done"),
            errors=result.get("errors", []),
            trace=trace,
            assumptions=result.get("assumptions", []),
            start=start,
            itinerary=result.get("itinerary", []),
            ics=result.get("ics") or None,
        )
    payload = result["__interrupt__"][0].value
    if payload["type"] == "need_info":
        return ScheduleResponse(
            thread_id=thread_id,
            status="need_info",
            trace=trace,
            questions=payload.get("questions", []),
            assumptions=payload.get("assumptions", []),
            start=start,
        )
    recommendation = payload["recommendation"]
    return ScheduleResponse(
        thread_id=thread_id,
        status="awaiting_confirmation",
        notice=payload.get("notice"),
        trace=trace,
        assumptions=payload.get("assumptions", []),
        start=start,
        route=_route(values, recommendation),
        recommendation=recommendation,
        alternatives=payload.get("alternatives", []),
        landlord_drafts=payload.get("landlord_drafts", []),
        agent_messages=payload.get("agent_messages", []),
    )


@router.post("", response_model=ScheduleResponse)
def start_schedule(req: ScheduleRequest, graph: SchedulerGraph) -> ScheduleResponse:
    """開始一次看房規劃。"""
    thread_id = str(uuid4())
    inputs = {
        "candidates": [c.model_dump(exclude_none=True) for c in req.candidates],
        "constraints": req.constraints.model_dump(exclude_none=True),
    }
    if req.message:
        inputs["request_text"] = req.message
    if req.user_id:
        inputs["user_id"] = req.user_id
    result = graph.invoke(inputs, {"configurable": {"thread_id": thread_id}})
    return _respond(graph, thread_id, result)


@router.post("/{thread_id}/resume", response_model=ScheduleResponse)
def resume_schedule(thread_id: str, req: ResumeRequest, graph: SchedulerGraph) -> ScheduleResponse:
    """使用者回覆後，接續同一次規劃。"""
    config = {"configurable": {"thread_id": thread_id}}
    snapshot = graph.get_state(config)
    if not snapshot.values:
        raise HTTPException(404, "找不到這次規劃（可能是後端重新啟動過），請重新開始")
    if not snapshot.next:
        raise HTTPException(409, "這次規劃已經結束，不需要再回覆")
    result = graph.invoke(Command(resume=req.model_dump(exclude_none=True)), config)
    return _respond(graph, thread_id, result)
