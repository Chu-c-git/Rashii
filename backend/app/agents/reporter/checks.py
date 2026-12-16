"""報告彙整 Agent 的交叉檢查（規劃書表 10「自主決策點」）。

每個檢查都是純函式，回傳 CheckResult：
  - passed：是否通過
  - note：給人看的說明
  - pending：無法自動補齊、要列入「待確認清單」的項目
  - gap：可以請使用者補資料後，退回對應 Agent 重跑的缺口 {agent, field, question, key?}

只讀各 Agent 的輸出，不改寫它們的欄位。
"""

from typing import Any, Literal, NotRequired, TypedDict

from app.agents.thresholds import LOW_CONFIDENCE, WIDE_INTERVAL_MAX_CONFIDENCE, WIDE_INTERVAL_RATIO

GapAgent = Literal["estimate", "finance", "scheduler"]

PHOTO_REQUEST_KEYWORDS = ("補照", "請拍", "請補")  # 空間鑑識 warnings 中的補照請求


class Gap(TypedDict):
    agent: GapAgent
    field: Literal["photos", "user_profile"]  # 使用者回答後寫入的輸入欄位
    question: str
    key: NotRequired[str]  # user_profile 缺口要補的欄位名（如 commute_address、mgmt_fee_monthly）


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


def _wide_interval_note(estimate: Any) -> str:
    """區間很寬時，說明信心因此被限制在上限以內；區間不寬則回傳空字串。"""
    point = field_of(estimate, "point", 0)
    if point <= 0:
        return ""
    width_ratio = (field_of(estimate, "high", 0) - field_of(estimate, "low", 0)) / point
    if width_ratio <= WIDE_INTERVAL_RATIO:
        return ""
    return f"（區間寬度達點估計的 {width_ratio:.0%}，信心上限為 {WIDE_INTERVAL_MAX_CONFIDENCE}）"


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
    cap_note = _wide_interval_note(estimate)
    if confidence < LOW_CONFIDENCE:
        reasons.append(f"估價信心 {confidence:.2f} 低於 {LOW_CONFIDENCE}")
    if critic_verdict == "escalate":
        # Critic 可能在達上限前就停止（例如重估沒有改善），所以不看退回次數
        reasons.append(f"決策審查未放行（已退回 {revision_count} 次），需由使用者判斷")
    elif critic_verdict != "approve" and revision_count >= max_revisions:
        reasons.append(f"決策審查退回 {revision_count} 次仍未放行")
    if reasons:
        return {
            "check": name,
            "passed": False,
            "note": "；".join(reasons) + "，報告標為低信心" + cap_note,
        }
    return {"check": name, "passed": True, "note": f"估價信心 {confidence:.2f}" + cap_note}


def check_dropped_cheapest(
    agent_messages: list[dict], finance_ranking: list[dict] | None
) -> CheckResult:
    """行程剔除的物件是否其實最划算。

    agent_messages：行程管家的協商紀錄。
    finance_ranking：[{listing_id, total_ntd, ...}]（FinanceResult.finance_ranking，成本由低到高）。
    """
    name = "行程剔除的物件是否最划算"
    dropped = [
        m["content"].get("drop")
        for m in agent_messages
        if m.get("sender") == "finance" and m.get("performative") == "accept"
    ]
    if not dropped:
        return {"check": name, "passed": True, "note": "行程沒有剔除物件"}
    costs = {
        r["listing_id"]: r["total_ntd"]
        for r in finance_ranking or []
        if r.get("total_ntd") is not None
    }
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


def _commute_minutes(finance_result: dict) -> int | None:
    """目標物件（finance_results 第一筆）的通勤單程分鐘數；未知或格式不對回傳 None。"""
    results = finance_result.get("finance_results")
    first = results[0] if isinstance(results, list) and results else None
    minutes = first.get("commute_one_way_minutes") if isinstance(first, dict) else None
    return minutes if isinstance(minutes, int) and not isinstance(minutes, bool) else None


# 總額必要項目（total_cost.missing_info，前綴 cost.）→ 中文名稱
COST_ITEM_NAMES = {
    "rent_monthly": "租金",
    "mgmt_fee_monthly": "管理費",
    "monthly_electricity_bill": "電費",
    "monthly_water_bill": "水費",
    "monthly_gas_bill": "瓦斯費",
}


def _first_finance_result(finance_result: dict) -> dict:
    results = finance_result.get("finance_results")
    first = results[0] if isinstance(results, list) and results else None
    return first if isinstance(first, dict) else {}


def _cost_blockers(finance_result: dict) -> list[str] | None:
    """擋住總額的項目（total_cost 的名稱）；沒有 missing_info 欄位（舊版替身）回傳 None。

    subsidy.／commute. 等前綴的缺漏不擋總額（補貼未知視為 0），不列入。
    """
    missing = _first_finance_result(finance_result).get("missing_info")
    if not isinstance(missing, list):
        return None
    return [
        m.removeprefix("cost.") for m in missing if isinstance(m, str) and m.startswith("cost.")
    ]


def _total_incomplete(
    finance_result: dict, user_profile: dict | None
) -> tuple[str | None, dict | None]:
    """淨總額算不出來時，回傳 (待確認說明, 可補問的缺口)。"""
    blockers = _cost_blockers(finance_result)
    errors = _first_finance_result(finance_result).get("errors")
    if blockers == ["mgmt_fee_monthly"] and not errors:
        if (user_profile or {}).get("mgmt_fee_monthly") is None:
            return None, {
                "agent": "finance",
                "field": "user_profile",
                "key": "mgmt_fee_monthly",
                "question": "請提供每月管理費（元/月，沒有管理費請填 0），以計算每月總成本",
            }
    if errors:
        return "每月真實成本無法算出總額：部分資料不合理，計算失敗", None
    if blockers:
        names = "、".join(COST_ITEM_NAMES.get(b, b) for b in blockers)
        return f"每月真實成本無法算出總額：缺少{names}", None
    return "每月真實成本無法算出總額：部分必要資訊缺漏", None


def check_finance(finance_result: dict | None, user_profile: dict | None) -> CheckResult:
    """財務精算是否產出完整的每月成本（總額）。通勤時間另見 check_commute。"""
    name = "每月真實成本"
    monthly = (finance_result or {}).get("monthly_cost")
    if not monthly or not isinstance(monthly, dict):
        # 沒有任何成本資料：問補充資料也沒有用，只列入待確認
        note = "財務精算沒有產出結果" if finance_result is None else "財務精算結果是空的"
        return {"check": name, "passed": False, "note": note, "pending": "每月真實成本尚未試算"}
    if monthly.get("net_total_ntd") is not None:
        return {"check": name, "passed": True, "note": "每月真實成本已試算"}

    pending, gap = _total_incomplete(finance_result or {}, user_profile)
    result: CheckResult = {"check": name, "passed": False, "note": "淨每月成本總額不完整"}
    if pending:
        result["pending"] = pending
    if gap:
        result["gap"] = gap  # 沒回答的缺口會由節點列入待確認，這裡不再重複寫 pending
    return result


def check_commute(finance_result: dict | None, user_profile: dict | None) -> CheckResult | None:
    """通勤時間是否因缺通勤地點而空白；沒有成本資料時不問（回傳 None）。

    通勤只算時間（不折算成本），所以不看 monthly_cost.commute_ntd，改看 commute_one_way_minutes。
    """
    name = "通勤時間"
    monthly = (finance_result or {}).get("monthly_cost")
    if not monthly or not isinstance(monthly, dict):
        return None
    minutes = _commute_minutes(finance_result or {})
    if minutes is not None:
        return {"check": name, "passed": True, "note": f"通勤單程約 {minutes} 分鐘"}
    if not (user_profile or {}).get("commute_address"):
        return {
            "check": name,
            "passed": False,
            "note": "缺通勤地點，通勤時間未計入",
            "gap": {
                "agent": "finance",
                "field": "user_profile",
                "key": "commute_address",
                "question": "請提供通勤地點（例如公司地址），以計算通勤時間",
            },
        }
    return {
        "check": name,
        "passed": False,
        "note": "通勤地點無法解析，通勤時間未計入",
        "pending": "通勤地點無法解析，通勤時間未計入",
    }
