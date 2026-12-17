"""行程管家 Agent 自己的 State（另開一張圖，不改共用的 app/agents/state.py，已在群組確認）。

注意：State 只放 JSON 型別（dict、list、str、int、float、bool、None），
這樣 checkpointer 存檔、interrupt 內容與 API 回傳都不用額外轉換。
"""

import operator
from typing import Annotated, Literal, TypedDict


class CandidateInput(TypedDict, total=False):
    """一間候選物件。listing_id 必填，其他欄位缺漏時由 Agent 判斷要推估還是追問。"""

    listing_id: str
    title: str  # 物件名稱，擬訊息時使用
    location: list[float]  # [緯度, 經度]
    address: str  # 地址；沒有座標時由 Agent 轉成座標
    room_type: str  # 套房／雅房／分租套房／整層住家，用來推估看房停留時間
    availability_text: str  # 房東說的可看時間（口語），例：「週六下午都可以」
    window: list[str]  # 已解析的可看時段 ["13:00", "18:00"]
    appointment: str  # 已和房東約定的時間 "14:30"；有值代表已約好（模式 B）
    must_see: bool  # 使用者標記「必看」
    asking_rent_ntd: int  # 開價（元／月）
    estimated_rent_ntd: int  # 市場分析 Agent 的估價中位數（元／月），用來判斷優先度
    monthly_cost_ntd: int  # 財務精算 Agent 算出的每月真實居住成本（元），協商時使用
    unavailable: bool  # 房東說當天不行


class UserConstraints(TypedDict, total=False):
    start_location: list[float]  # 出發地 [緯度, 經度]（看完也回到這裡）
    start_address: str  # 出發地地址；沒有座標時由 Agent 轉成座標
    date: str  # 看房日期 "2026-11-14"，產生行事曆檔用
    available_from: str  # 使用者當天可以開始看房的時間 "13:00"
    available_until: str  # 使用者當天最晚看到幾點 "18:00"
    mode: Literal["transit", "driving", "walking", "bicycling"]
    allow_taxi: bool
    allow_split_days: bool  # 能不能改天再來看
    hourly_wage_ntd: float  # 時薪（元／小時），來自長期記憶


Performative = Literal["request", "propose", "accept", "reject", "inform"]


class AgentMessage(TypedDict):
    """Agent 之間的訊息（參考 FIPA-ACL 的言語行為分類）。"""

    sender: str  # 例："scheduler"
    receiver: str  # 例："finance"
    performative: Performative
    content: dict
    reason: str  # 給人看的理由


class TraceStep(TypedDict):
    """行程管家每一步的判斷，給前端顯示「Agent 在想什麼」。"""

    node: str  # 節點名稱，例：plan
    stage: str  # 感知／規劃／協商／反思／人機協作／行動
    detail: str  # 給人看的一句話


class SchedulerState(TypedDict, total=False):
    # --- 輸入 ---
    candidates: list[CandidateInput]
    constraints: UserConstraints
    request_text: str  # 使用者用文字描述的需求（選填），由 interpret 轉成條件
    user_id: str  # 用來記住使用者偏好（長期記憶）；沒有就不記
    interpreted: bool  # request_text 已經解讀過
    recalled: bool  # 已經讀過長期記憶

    # --- 查資料庫補齊的內容（enrich）---
    data_notes: list[str]  # 從資料庫補了哪些欄位、用了哪些區域統計，併入 assumptions 告知使用者

    # --- 檢查與推估（每次重新檢查時覆寫）---
    visits: list[dict]  # 給求解器的物件：listing_id, earliest, latest, duration, priority, location
    assumptions: list[str]  # Agent 自行推估並標記的項目
    questions: list[str]  # 需要問使用者的問題
    # 與 questions 一一對應，都附 "question"：
    #   {"scope": "constraints", "field": "start_address" | "available_time"}
    #   {"scope": "candidate", "listing_id", "title", "field": "address" | "window"}
    missing: list[dict]
    planning_mode: Literal["A", "B"]  # A：還沒約，反推建議時段；B：都已約好，檢查可行性
    defaulted_fields: list[str]  # 行程管家自行套用預設值的條件欄位（不寫進長期記憶）

    # --- 排程與協商 ---
    plan: dict  # alternatives.TripPlan 轉成的 dict
    sensitivity: dict  # 改約假設樂觀／預設／悲觀時的最佳方案
    protected: list[str]  # 協商後不可剔除的物件
    negotiation_rounds: int
    negotiation_outcome: Literal["none", "accepted", "rejected"]  # 最近一輪協商的結果
    agent_messages: Annotated[list[AgentMessage], operator.add]  # Agent 之間的協商紀錄（累積）
    trace: Annotated[list[TraceStep], operator.add]  # 每一步的判斷（累積）

    # --- 推薦與使用者確認 ---
    recommendation: dict  # kind, summary, cost, explanation, schedule, second_day
    landlord_drafts: list[dict]  # [{listing_id, text}]，只是草稿，由使用者自行發送
    user_decision: dict
    reply_notice: str  # 看不懂房東回覆時給使用者的提示（看懂後清空）
    replan_count: int

    # --- 最終輸出 ---
    # [{day, listing_id, title, address(可為 None), lat, lng, start, end}]；confirm 的 route 同格式
    itinerary: list[dict]
    ics: str  # 行事曆檔內容（有提供 date 時才產生）
    status: Literal[
        "invalid_request", "need_info", "awaiting_confirmation", "done", "cancelled", "gave_up"
    ]
    errors: list[str]  # 輸入格式錯誤（status 為 invalid_request 時）
