"""Subsidy_Rules：臺北市學生租屋補貼試算（單月核發，依身分標籤查表）。

只依身分標籤查表並受實際月租金約束；不做複雜戶籍／直系親屬審查。
所有輸出金額（元/月）以 round(value, 1) 處理。
"""

from dataclasses import dataclass, field
from typing import Literal

StudentCategory = Literal["general", "social_disadvantaged", "economic_disadvantaged"]

# 單月中央補助上限（元/月）
CENTRAL_BASE: dict[str, float] = {
    "general": 3600.0,  # 一般單身學生
    "social_disadvantaged": 6000.0,  # 社會弱勢（原住民、身心障礙等）
    "economic_disadvantaged": 7000.0,  # 經濟弱勢（低收、中低收入戶）
}
TAIPEI_REGISTERED_BONUS = 1000.0  # 設籍且租於臺北市加碼（元/月）
TAIPEI_CITY = "台北市"


@dataclass
class SubsidyResult:
    eligible: bool | None  # None = 資訊不足，需要詢問使用者
    monthly_amount: float = 0.0  # 單月實際補貼（元/月）
    reasons: list[str] = field(default_factory=list)
    missing_info: list[str] = field(default_factory=list)


def _normalize_city(city: str) -> str:
    """去除空白並將「臺」正規化為「台」，讓兩種寫法都能比對。"""
    return city.strip().replace("臺", "台")


def calculate_student_subsidy(
    monthly_rent: float | None,
    student_category: str | None,
    city: str | None,
    is_taipei_registered: bool | None,
    is_self_reported_rooftop: bool | None,
) -> SubsidyResult:
    """計算單月學生租屋補貼。

    1. 自述頂樓加蓋（True） 即無任何補貼，優先於其他判斷。
    2. 必要資訊缺漏 eligible=None、金額保守為 0.0，並列出 missing_info。
    3. max = 中央上限 + （租於臺北市且設籍 1000 : 0）；實際補貼 = round(min(月租, max), 1)。
    """
    if is_self_reported_rooftop is True:
        return SubsidyResult(
            eligible=False,
            monthly_amount=0.0,
            reasons=["自述為頂樓加蓋，無法享有任何租屋補貼"],
        )

    if monthly_rent is not None and monthly_rent < 0:
        raise ValueError(f"monthly_rent 不可為負數，收到 {monthly_rent}")
    if student_category is not None and student_category not in CENTRAL_BASE:
        raise ValueError(f"未知的 student_category：{student_category!r}")

    missing: list[str] = []
    if monthly_rent is None:
        missing.append("monthly_rent")
    if student_category is None:
        missing.append("student_category")
    if city is None:
        missing.append("city")
    if is_taipei_registered is None:
        missing.append("is_taipei_registered")
    if is_self_reported_rooftop is None:
        missing.append("is_self_reported_rooftop")
    if missing:
        return SubsidyResult(eligible=None, monthly_amount=0.0, missing_info=missing)

    assert monthly_rent is not None and student_category is not None and city is not None
    bonus = (
        TAIPEI_REGISTERED_BONUS
        if _normalize_city(city) == TAIPEI_CITY and is_taipei_registered
        else 0.0
    )
    max_monthly_subsidy = CENTRAL_BASE[student_category] + bonus
    amount = round(min(monthly_rent, max_monthly_subsidy), 1)
    return SubsidyResult(
        eligible=True,
        monthly_amount=amount,
        reasons=[
            f"單月補貼上限 {max_monthly_subsidy:.1f} 元，受實際月租金約束"
        ],
    )