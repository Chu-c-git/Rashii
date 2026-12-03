"""報告彙整 Agent 的交叉檢查（規劃書表 10「自主決策點」）。

每個檢查都是純函式，回傳 CheckResult：
  - passed：是否通過
  - note：給人看的說明
  - pending：無法自動補齊、要列入「待確認清單」的項目
  - gap：可以請使用者補資料後，退回對應 Agent 重跑的缺口 {agent, field, question}

只讀各 Agent 的輸出，不改寫它們的欄位。
"""

from typing import Any, Literal, NotRequired, TypedDict

GapAgent = Literal["estimate", "finance", "scheduler"]

LOW_CONFIDENCE = 0.5  # 估價信心低於此值，報告標為低信心
PHOTO_REQUEST_KEYWORDS = ("補照", "請拍", "請補")  # 空間鑑識 warnings 中的補照請求


class Gap(TypedDict):
    agent: GapAgent
    field: Literal["photos", "user_profile"]  # 使用者回答後寫入的輸入欄位
    question: str


class CheckResult(TypedDict):
    check: str
    passed: bool
    note: str
    pending: NotRequired[str]
    gap: NotRequired[Gap]


def field_of(obj: Any, name: str, default: Any = None) -> Any:
    """同時支援 Pydantic 物件與 dict（經過 checkpointer 或 Studio 輸入後可能是 dict）。"""
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def check_estimate(
    estimate: Any, critic_verdict: str | None, revision_count: int, max_revisions: int
) -> CheckResult:
    """低信心估價：沒有估價、樣本不足、信心過低，或 Critic 達上限仍未放行。"""
    name = "估價可信度"
    if estimate is None:
        return {
            "check": name,
            "passed": False,
            "note": "沒有估價結果",
            "pending": "沒有估價結果，無法判斷開價是否合理",
        }
    if field_of(estimate, "insufficient_sample", False):
        return {
            "check": name,
            "passed": False,
            "note": "比較案例樣本不足，不提供估價",
            "pending": "附近比較案例不足，估價僅供參考",
        }
    reasons = []
    confidence = field_of(estimate, "confidence", 0.0)
    if confidence < LOW_CONFIDENCE:
        reasons.append(f"估價信心 {confidence:.2f} 低於 {LOW_CONFIDENCE}")
    if critic_verdict == "escalate":
        # Critic 可能在達上限前就停止（例如重估沒有改善），所以不看退回次數
        reasons.append(f"決策審查未放行（已退回 {revision_count} 次），需由使用者判斷")
    elif critic_verdict != "approve" and revision_count >= max_revisions:
        reasons.append(f"決策審查退回 {revision_count} 次仍未放行")
    if reasons:
        return {"check": name, "passed": False, "note": "；".join(reasons) + "，報告標為低信心"}
    return {"check": name, "passed": True, "note": f"估價信心 {confidence:.2f}"}


def check_dropped_cheapest(
    agent_messages: list[dict], finance_ranking: list[dict] | None
) -> CheckResult:
    """行程剔除的物件是否其實最划算。

    agent_messages：行程管家的協商紀錄。
    finance_ranking：[{listing_id, total_ntd}]（財務精算的成本排名，格式提案中）。
    """
    name = "行程剔除的物件是否最划算"
    dropped = [
        m["content"].get("drop")
        for m in agent_messages
        if m.get("sender") == "finance" and m.get("performative") == "accept"
    ]
    if not dropped:
        return {"check": name, "passed": True, "note": "行程沒有剔除物件"}
    costs = {r["listing_id"]: r["total_ntd"] for r in finance_ranking or [] if "total_ntd" in r}
    if not costs:
        return {
            "check": name,
            "passed": True,
            "note": f"行程剔除了 {'、'.join(dropped)}，但沒有成本排名可比對",
        }
    cheapest = min(costs, key=costs.get)
    if cheapest in dropped:
        return {
            "check": name,
            "passed": False,
            "note": f"行程剔除了 {cheapest}，但它的每月成本最低",
            "pending": f"{cheapest} 每月成本最低卻被排除在行程外，是否改約另外安排？",
        }
    return {"check": name, "passed": True, "note": "被剔除的物件不是成本最低者"}


def check_data_conflicts(conflicts: list[str]) -> list[CheckResult]:
    """刊登資料的矛盾一律列入待確認清單（只有 591 入口才有）。"""
    return [
        {"check": "刊登資料矛盾", "passed": False, "note": c, "pending": f"向房東確認：{c}"}
        for c in conflicts
    ]


def check_photo_requests(features: Any) -> list[CheckResult]:
    """空間鑑識提出的補照請求：可請使用者補照後重跑估價。"""
    warnings = field_of(features, "warnings", []) or []
    return [
        {
            "check": "空間鑑識補照請求",
            "passed": False,
            "note": w,
            "gap": {"agent": "estimate", "field": "photos", "question": w},
        }
        for w in warnings
        if any(k in w for k in PHOTO_REQUEST_KEYWORDS)
    ]


def check_finance(finance_result: dict | None, user_profile: dict | None) -> CheckResult:
    """財務精算是否產出，以及通勤成本是否因缺通勤地點而空白。"""
    name = "每月真實成本"
    if finance_result is None:
        return {
            "check": name,
            "passed": False,
            "note": "財務精算沒有產出結果",
            "pending": "每月真實成本尚未試算",
        }
    monthly = finance_result.get("monthly_cost") or {}
    if monthly.get("commute_ntd") is None and not (user_profile or {}).get("commute_address"):
        return {
            "check": name,
            "passed": False,
            "note": "缺通勤地點，通勤成本未計入",
            "gap": {
                "agent": "finance",
                "field": "user_profile",
                "question": "請提供通勤地點（例如公司地址），以計算通勤成本",
            },
        }
    return {"check": name, "passed": True, "note": "每月真實成本已試算"}
