"""Agent 之間共用的 State 契約。

這是全組的「介面約定」：每個 Agent 只讀寫自己負責的欄位。
改動欄位前請先在群組討論，PR 模板中也要勾選。

TODO(練習 1)：和組員一起把下面標 TODO 的模型補完。
  - 依報告表 4~8 列出每個 Agent 的輸入與輸出
  - 數值欄位要標單位（元/月、坪、分鐘），避免組員之間誤解
  - 想一想：哪些欄位會被 Critic 退回時覆寫？哪些要累積（例如 critic_notes）？
    累積型欄位可用 Annotated[list[str], operator.add] 作為 reducer
"""

import operator
from datetime import date
from typing import Annotated, Literal, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages
from pydantic import BaseModel, Field

BuildingType = Literal["公寓", "電梯大樓", "透天", "套房大樓"]
RenovationLevel = Literal["老舊", "一般", "新裝潢"]
# 統一房型：與統計資料庫、app/data/repository.py 使用的房型一致；
# 591 的房型若無法對應到這四種，一律存 None
RoomType = Literal["整層住家", "獨立套房", "分租套房", "雅房"]


class FieldEvidence[T](BaseModel):
    """
    單一特徵欄位：值 + 信心分數 + 來源照片（報告表 4 的要求）。
    T 為 value 的型別，例如 FieldEvidence[float]（坪數）、FieldEvidence[bool]（是否有電梯）。
    """

    value: T | None = None
    confidence: float = Field(0.0, ge=0.0, le=1.0)
    source_photos: list[int] = Field(default_factory=list, description="對應 photos 的索引")


class PropertyFeatures(BaseModel):
    """空間鑑識 Agent 的輸出。已放幾個範例欄位，請依估價需要擴充。"""

    building_type: FieldEvidence[BuildingType] = Field(
        default_factory=FieldEvidence[BuildingType],
        description="建物型態；從外觀、樓梯間、電梯判斷",
    )
    area_ping: FieldEvidence[float] = Field(
        default_factory=FieldEvidence[float],
        description="室內坪數（坪）；以門、床、磁磚等已知尺寸物品推估",
    )
    renovation_level: FieldEvidence[RenovationLevel] = Field(
        default_factory=FieldEvidence[RenovationLevel], description="屋況/裝潢等級"
    )
    housing_floor: FieldEvidence[int] = Field(
        default_factory=FieldEvidence[int], description="所在樓層(單位: 樓，地下室用負數)"
    )
    has_elevator: FieldEvidence[bool] = Field(
        default_factory=FieldEvidence[bool], description="是否有電梯"
    )
    warnings: list[str] = Field(default_factory=list, description="錯誤與警告訊息")


class Comparable(BaseModel):
    """市場分析 Agent 找到的單筆比較案例。

    【提案中，待市場分析負責人確認】Critic 用這些欄位檢查「比較案例品質」：
    距離、時間、屋齡差距是否過大，以及差異調整是否有說明。
    """

    id: str = Field(description="案例識別碼，RentEstimate.cited_comparables 以此引用")
    source: Literal["實價登錄", "591"]
    rent: int = Field(description="原始租金（元/月）")
    area_ping: float | None = Field(None, description="坪數（坪）")
    distance_m: float | None = Field(None, description="與本物件距離（公尺）")
    deal_date: date | None = Field(None, description="成交日期（實價登錄）或刊登日期（591）")
    building_age_years: float | None = Field(None, description="屋齡（年）")
    floor: int | None = Field(None, description="樓層")
    room_type: str | None = Field(None, description="房型，例如套房/雅房/2房")
    adjusted_rent: int | None = Field(None, description="依特徵差異調整後的租金（元/月）")
    adjustment_notes: list[str] = Field(
        default_factory=list, description="調整理由，例如「屋齡較新 +5%」"
    )


class RentEstimate(BaseModel):
    """市場分析 Agent 的估價結果。

    【提案中，待市場分析負責人確認】Critic 用這些欄位檢查：
    推理依據是否引用真實存在的特徵與案例、區間寬度與信心是否一致。
    """

    low: int = Field(description="區間下限（元/月）")
    high: int = Field(description="區間上限（元/月）")
    point: int = Field(description="點估計（元/月）")
    confidence: float = Field(0.0, ge=0.0, le=1.0)
    cited_features: list[str] = Field(
        default_factory=list, description="引用的 PropertyFeatures 欄位名稱"
    )
    cited_comparables: list[str] = Field(default_factory=list, description="引用的 Comparable.id")
    reasoning: str = Field("", description="推理依據的文字說明")
    insufficient_sample: bool = Field(
        False, description="條件放寬到上限仍樣本不足時為 True，此時不應硬給估價"
    )


# approve：通過；redo_*：退回對應 Agent；
# escalate：無法再靠重估改善（達上限、沒有改善、樣本不足），以低信心輸出並交給使用者判斷
CriticVerdict = Literal["approve", "redo_features", "redo_market", "escalate"]

# Critic 結構化回傳的問題代碼；被退回的 Agent 依代碼決定要做什麼，不需 LLM 解讀
CriticIssueCode = Literal[
    "low_feature_confidence",  # 引用的特徵信心太低 → 空間鑑識重看 field
    "missing_feature_value",  # 引用的特徵沒有值 → 空間鑑識重看 field
    "unknown_feature",  # 引用了不存在的特徵 → 市場分析不要引用 field
    "unknown_comparable",  # 引用了不存在的案例 → 市場分析排除 comparable_ids
    "too_few_comparables",  # 案例不足 → 市場分析放寬查詢條件
    "price_order",  # 下限 ≤ 點估計 ≤ 上限 不成立 → 市場分析修正
    "width_confidence_mismatch",  # 區間很寬卻高信心 → 市場分析收斂區間或調低信心
    "high_dispersion",  # 比較案例租金離散度過高 → 市場分析收緊房型／坪數條件、排除離群值
]


class CriticIssue(BaseModel):
    """Critic 發現的單一問題（結構化）。

    被退回的 Agent 讀 target、code、field、comparable_ids 即可，不需 LLM 解讀。
    """

    target: Literal["features", "market"] = Field(description="由誰修正：空間鑑識或市場分析")
    code: CriticIssueCode
    field: str | None = Field(None, description="有問題的 PropertyFeatures 欄位名稱")
    comparable_ids: list[str] = Field(default_factory=list, description="有問題的 Comparable.id")
    message: str = Field(description="給人看的說明，與 critic_notes 相同")


class Listing(BaseModel):
    """任務分派 Agent 整理出的物件刊登資料；兩種入口（591 網址、上傳照片）都轉成這個格式。"""

    source: Literal["591", "user"] = Field(description="591：由網址擷取；user：使用者自行輸入")
    source_id: str | None = Field(None, description="591 物件編號，例如 R22408110")
    rent_ntd: int | None = Field(None, description="開價（元/月）")
    address: str | None = None
    area_ping: float | None = Field(None, description="刊登坪數（坪）；照片入口通常為 None")
    floor: int | None = Field(None, description="所在樓層（樓）；地下室用負數；照片入口通常為 None")
    age_years: float | None = Field(None, description="屋齡（年）")
    room_type: RoomType | None = Field(None, description="房型（統一房型）；無法對應時為 None")
    included_fees: list[str] = Field(
        default_factory=list, description="租金已包含的費用，例如 水、電、管理費"
    )
    service_fee: bool | None = Field(None, description="是否收仲介服務費")


class RentState(TypedDict, total=False):
    """估價主圖的 State。行程管家與財務精算之後可以另開一張圖與自己的 State。"""

    # --- 使用者輸入 ---
    photos: list[str]
    address: str | None

    # --- 任務分派 Agent（F1：放在 RentState，估價小圖與市場分析才拿得到）---
    listing: Listing | None
    location: list[float] | None  # [緯度, 經度]

    # --- 空間鑑識 Agent ---
    features: PropertyFeatures | None

    # --- 市場分析 Agent（提案中，待市場分析負責人確認）---
    comparables: list[Comparable]
    estimate: RentEstimate | None
    # 放寬了哪些條件與理由；每輪累積，方便事後追查
    query_log: Annotated[list[str], operator.add]

    # --- 決策審查 Agent（Critic）---
    critic_verdict: CriticVerdict | None
    # 本輪要修正的具體指示（覆寫）：被退回的 Agent 只需處理這一輪的問題
    critic_notes: list[str]
    # 同一批問題的結構化版本（覆寫）：被退回的 Agent 讀這個即可，不需 LLM 解讀 critic_notes
    critic_feedback: list[CriticIssue]
    # 每輪審查紀錄（累積）：用於最終報告的「審查紀錄」與判斷是否有改善
    critic_history: Annotated[list[str], operator.add]
    # 已退回次數，達 MAX_REVISIONS 時停止迴圈
    revision_count: int
    # 上一輪找到的問題數，用來判斷「重估是否有改善」
    critic_issue_count: int | None


# ======================================================================
# 總控主圖（任務分派 → 估價 → 財務 ∥ 行程 → 報告彙整）
# 【提案中，需先在群組討論】只新增，不改上面任何既有欄位。
# ======================================================================


TaskName = Literal["estimate", "finance", "scheduler"]


class FinanceMonthlyCost(TypedDict, total=False):
    """單一物件的每月成本摘要（元/月），給報告彙整讀取。"""

    rent_ntd: float | None  # 租金（元/月）
    electricity_ntd: float | None  # 電費（元/月）
    water_ntd: float | None  # 水費（元/月）
    gas_ntd: float | None  # 瓦斯費（元/月）
    subsidy_ntd: float | None  # 補貼（元/月）；正數表示減少的金額
    commute_ntd: float | None  # 通勤成本（元/月）
    net_total_ntd: float | None  # 淨每月成本（元/月）
    data_quality: str  # complete / estimated / incomplete，意義同財務 ListingResult.data_quality


class FinanceResult(TypedDict, total=False):
    """財務精算的結果。

    由總控的 finance 轉接節點寫入；`finance_*` 欄位為
    `app.agents.finance.pipeline.run_finance` 的原始輸出，`monthly_cost` 為目標物件的摘要。
    報告彙整只讀 `monthly_cost` 與 `finance_ranking`。
    """

    monthly_cost: FinanceMonthlyCost | None
    finance_results: list[dict]
    finance_ranking: list[dict]
    finance_unranked: list[dict]
    finance_questions_for_landlord: list[dict]
    finance_questions_for_tenant: list[dict]
    finance_sensitivity: dict
    finance_notes: list[str]


class SupervisorState(RentState, total=False):
    """總控主圖的 State。繼承 RentState，讓估價主圖可以直接共用欄位。

    中間五個 Agent 的欄位不在這裡改；財務精算與行程管家的結果由總控圖的轉接節點包成 dict 放進來。
    """

    # --- A2A 入口：對外只有這張圖提供 A2A，文字 Part 會寫進 messages ---
    messages: Annotated[list[AnyMessage], add_messages]

    # --- 使用者輸入（兩種入口擇一：listing_url，或 photos + address + asking_rent_ntd）---
    listing_url: str | None
    asking_rent_ntd: int | None  # 照片入口時由使用者提供的開價（元/月）
    user_text: str | None
    schedule_request: dict | None  # 行程管家需要的 candidates / constraints；有值才排行程
    user_profile: dict | None  # 通勤地點、補貼身分等；財務精算使用

    # --- 任務分派 Agent（listing、location 定義於 RentState）---
    data_conflicts: list[str]  # 刊登欄位彼此矛盾之處（只有 591 入口才有）
    task_plan: list[TaskName]

    # --- 財務精算／行程管家的結果（轉接節點寫入）---
    finance_result: FinanceResult | None
    # 錯誤約定：schedule_request 不合法時，轉接節點不執行行程管家，改寫入
    # {"status": "invalid_request", "errors": [說明...]}；報告彙整會把 errors 列為待確認
    schedule_result: dict | None

    # --- 報告彙整 Agent ---
    report: dict | None
    report_checks: list[dict]  # 每項交叉檢查的結果（覆寫）
    rerun_requests: list[dict]  # [{agent, reason}]：要退回補齊的 Agent（覆寫）
    rerun_count: int  # 已退回補齊的輪數，上限見 reporter.node.MAX_RERUNS
    pending_confirmations: list[str]  # 無法自動補齊、需要使用者確認的項目
