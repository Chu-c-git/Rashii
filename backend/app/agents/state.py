"""Agent 之間共用的 State 契約。

這是全組的「介面約定」：每個 Agent 只讀寫自己負責的欄位。
改動欄位前請先在群組討論，PR 模板中也要勾選。

TODO(練習 1)：和組員一起把下面標 TODO 的模型補完。
  - 依報告表 4~8 列出每個 Agent 的輸入與輸出
  - 數值欄位要標單位（元/月、坪、分鐘），避免組員之間誤解
  - 想一想：哪些欄位會被 Critic 退回時覆寫？哪些要累積（例如 critic_notes）？
    累積型欄位可用 Annotated[list[str], operator.add] 作為 reducer
"""

from typing import Literal, TypedDict, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")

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
    """市場分析 Agent 找到的單筆比較案例。"""

    # TODO(練習 1)：來源（實價登錄/591）、租金、坪數、距離、成交/刊登日期、與本物件的差異調整 ...
    pass


class RentEstimate(BaseModel):
    """市場分析 Agent 的估價結果。"""

    # TODO(練習 1)：區間下限/上限、點估計、信心、推理依據（引用哪些特徵與案例）...
    pass


CriticVerdict = Literal["approve", "redo_features", "redo_market"]


class RentState(TypedDict, total=False):
    """估價主圖的 State。行程管家與財務精算之後可以另開一張圖與自己的 State。"""

    # --- 使用者輸入 ---
    photos: list[str]
    address: str | None

    # --- 空間鑑識 Agent ---
    features: PropertyFeatures | None

    # --- 市場分析 Agent ---
    # TODO(練習 1)：comparables、estimate、query_log（放寬了哪些條件與理由）

    # --- 決策審查 Agent（Critic）---
    critic_verdict: CriticVerdict | None
    critic_notes: list[str]
    revision_count: int
