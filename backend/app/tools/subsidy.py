"""Subsidy_Rules：租金補貼資格規則引擎。"""

from dataclasses import dataclass, field


@dataclass
class TenantProfile:
    """來自長期記憶的使用者資料。"""

    # TODO(練習 6)：依內政部當年度租金補貼規定補齊（年齡、家庭成員、所得、是否有自有住宅、身分別…）
    monthly_income: float | None = None


@dataclass
class SubsidyResult:
    eligible: bool | None  # None = 資訊不足，需要詢問使用者
    monthly_amount: float = 0.0
    reasons: list[str] = field(default_factory=list)
    missing_info: list[str] = field(default_factory=list)


def check_eligibility(
    profile: TenantProfile, district: str, landlord_allows_registration: bool | None
) -> SubsidyResult:
    """TODO(練習 6)：
      - 規則每年會變，把級距與金額放在常數或設定檔，並註明資料年度與來源
      - 任一必要資訊缺漏 → eligible=None 並列出 missing_info（報告：資訊不足時詢問使用者）
      - 房東不同意申報 → 不符合，並在 reasons 說明
    """
    raise NotImplementedError("TODO(練習 6)")
