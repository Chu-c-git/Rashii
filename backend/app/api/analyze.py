"""總控主圖的 API：使用者從這裡進入完整流程（估價、財務、行程、報告）。

流程（前端照這兩支呼叫即可）：
  1. POST /api/analyze
       送出 591 網址或照片＋地址＋開價 → 回傳 thread_id 與目前狀態
  2. POST /api/analyze/{thread_id}/resume
       使用者回答問題後接續同一次分析 → 回傳新的狀態
  status 為 interrupted 時代表流程停下來等使用者，interrupt 欄位是要問的內容；
  依 interrupt.type 決定要顯示哪種表單、resume 要送什麼：
    - need_input（任務分派）：{"photos": [...], "address": "...", "asking_rent_ntd": 18000}
    - fill_gaps（報告彙整）：{"photos": [...]} 或 {"user_profile": {...}}
      （commute_address 通勤地址、mgmt_fee_monthly 管理費元/月且 0 代表沒有，問哪個看 gaps[].key）；
      不補就送 {"skip": true}
    - need_info／awaiting_confirmation（行程管家）：格式同 /api/schedule 的 resume
  status 為 done 時 report 是最終報告。

注意：目前用記憶體保存進行中的分析（InMemorySaver），後端重新啟動後 thread_id 會失效。
"""

from functools import lru_cache
from typing import Annotated, Any, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from fastapi.encoders import jsonable_encoder
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.agents.supervisor.graph import build_supervisor_graph

router = APIRouter(prefix="/analyze", tags=["analyze"])


# ---------- 請求 ----------


class AnalyzeRequest(BaseModel):
    """兩種入口擇一：listing_url（591 網址），或 photos＋address＋asking_rent_ntd。"""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {"listing_url": "https://rent.591.com.tw/12345678"},
                {
                    "photos": ["data:image/jpeg;base64,..."],
                    "address": "臺北市文山區指南路二段64號",
                    "asking_rent_ntd": 18000,
                },
            ]
        }
    )

    listing_url: str | None = Field(None, description="591 物件網址")
    photos: list[str] = Field(default_factory=list, description="照片 base64 data URL")
    address: str | None = Field(None, description="物件地址；用來找附近的比較案例")
    asking_rent_ntd: int | None = Field(None, ge=0, description="開價（元/月）")
    user_text: str | None = Field(None, description="使用者的文字描述（選填）")
    schedule_request: dict[str, Any] | None = Field(
        None, description="要排看房行程時才填，格式同 /api/schedule 的 candidates／constraints"
    )
    user_profile: dict[str, Any] | None = Field(
        None, description="財務精算用：通勤地點（commute_address）、補貼身分等"
    )

    @model_validator(mode="after")
    def _has_entry(self):
        if not (self.listing_url or self.photos or self.address):
            raise ValueError("請提供 591 網址，或照片／地址其中之一")
        return self


class ResumeRequest(BaseModel):
    """使用者對 interrupt 的回答；格式依 interrupt.type 而定（見本檔開頭說明）。"""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {"answer": {"photos": ["data:image/jpeg;base64,..."]}},
                {"answer": {"user_profile": {"commute_address": "臺北市信義區"}}},
                {"answer": {"skip": True}},
            ]
        }
    )

    answer: dict[str, Any] = Field(min_length=1, description="要回傳給流程的內容")


# ---------- 回應 ----------


class AnalyzeResponse(BaseModel):
    thread_id: str
    status: Literal["interrupted", "done"]
    interrupt: dict[str, Any] | None = Field(
        None, description="interrupted 時要問使用者的內容；type 決定表單種類"
    )
    report: dict[str, Any] | None = Field(None, description="done 時的最終報告")
    pending_confirmations: list[str] = Field(
        default_factory=list, description="無法自動補齊、需要使用者確認的項目"
    )


@lru_cache
def get_analyze_graph():
    """整個後端共用一張總控主圖；InMemorySaver 讓 interrupt 可以跨請求暫停與恢復。"""
    return build_supervisor_graph(checkpointer=InMemorySaver())


SupervisorGraph = Annotated[Any, Depends(get_analyze_graph)]


def _respond(thread_id: str, result: dict) -> AnalyzeResponse:
    # State 裡有 Pydantic 物件（Listing、RentEstimate…），先轉成純 JSON 再回傳
    if "__interrupt__" in result:
        return AnalyzeResponse(
            thread_id=thread_id,
            status="interrupted",
            interrupt=jsonable_encoder(result["__interrupt__"][0].value),
        )
    return AnalyzeResponse(
        thread_id=thread_id,
        status="done",
        report=jsonable_encoder(result.get("report")),
        pending_confirmations=result.get("pending_confirmations") or [],
    )


@router.post("", response_model=AnalyzeResponse)
def start_analyze(req: AnalyzeRequest, graph: SupervisorGraph) -> AnalyzeResponse:
    """開始一次完整分析。"""
    thread_id = str(uuid4())
    inputs = req.model_dump(exclude_none=True)
    if not inputs.get("photos"):
        inputs.pop("photos", None)  # 沒照片時不要傳空清單，交給任務分派判斷要不要問
    result = graph.invoke(inputs, {"configurable": {"thread_id": thread_id}})
    return _respond(thread_id, result)


@router.post("/{thread_id}/resume", response_model=AnalyzeResponse)
def resume_analyze(thread_id: str, req: ResumeRequest, graph: SupervisorGraph) -> AnalyzeResponse:
    """使用者回答後，接續同一次分析。"""
    config = {"configurable": {"thread_id": thread_id}}
    snapshot = graph.get_state(config)
    if not snapshot.values:
        raise HTTPException(404, "找不到這次分析（可能是後端重新啟動過），請重新開始")
    if not snapshot.next:
        raise HTTPException(409, "這次分析已經結束，不需要再回覆")
    result = graph.invoke(Command(resume=req.answer), config)
    return _respond(thread_id, result)
