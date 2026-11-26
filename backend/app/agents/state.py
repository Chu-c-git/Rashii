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

from pydantic import BaseModel, Field

BuildingType = Literal["公寓", "電梯大樓", "透天", "套房大樓"]
RenovationLevel = Literal["老舊", "一般", "新裝潢"]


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


CriticVerdict = Literal["approve", "redo_features", "redo_market"]


class RentState(TypedDict, total=False):
    """估價主圖的 State。行程管家與財務精算之後可以另開一張圖與自己的 State。"""

    # --- 使用者輸入 ---
    photos: list[str]
    address: str | None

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
    # 每輪審查紀錄（累積）：用於最終報告的「審查紀錄」與判斷是否有改善
    critic_history: Annotated[list[str], operator.add]
    # 已退回次數，達 MAX_REVISIONS 時停止迴圈
    revision_count: int
