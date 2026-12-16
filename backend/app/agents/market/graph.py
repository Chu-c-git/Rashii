"""2. 市場分析 Agent：H3 逐圈檢索、確定性全包計價與 Critic 退回重算（8 節點子圖）。"""

import json
from datetime import date
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field

from app.agents.llm import get_llm
from app.agents.market.tool_client import MarketToolError, MarketTools, get_market_tools
from app.agents.reporter.checks import field_of
from app.agents.state import Comparable, RentEstimate, RentState
from app.agents.thresholds import MIN_FEATURE_CONFIDENCE
from app.tools.real_estate import (
    DEFAULT_START_RINGS,
    MAX_H3_RINGS,
    MIN_COMPARABLES_REQUIRED,
    RING_STEP_M,
    adjust_comparable,
    compute_rent_cv,
    estimate_rent_range,
    filter_by_area,
    filter_rent_outliers,
    infer_room_type,
)

CONFLICT_KEYWORDS = ("租金", "電梯", "坪", "樓層")
DEFAULT_MONTHS = 12
RELAXED_MONTHS = 24
KNOWN_FEATURE_FIELDS = (
    "building_type",
    "area_ping",
    "renovation_level",
    "housing_floor",
    "has_elevator",
)

FEEDBACK_SYSTEM_PROMPT = (
    "你是台灣租屋市場分析系統的回饋解析器。"
    "請將 Critic 的退回修正指示轉換為結構化的查詢過濾參數：\n"
    "- exclude_ids：若指示提到特定案例編號有問題（如引用不存在或異常），填入需排除的 ID\n"
    "- max_age_diff：若指示提到屋齡差距過大，填入建議的最大屋齡差（年，整數）\n"
    "- force_relax：若指示要求放寬查詢條件或增加比較案例數量，設為 true"
)


class CriticFeedbackFilters(BaseModel):
    """Critic 退回指示解析後的結構化過濾參數。"""

    exclude_ids: list[str] = Field(default_factory=list, description="需排除的比較案例 ID")
    max_age_diff: int | None = Field(None, ge=0, description="目標與案例的最大屋齡差（年）")
    force_relax: bool = Field(False, description="是否需要放寬查詢範圍或條件")


class MarketState(RentState, total=False):
    """市場分析子圖 State（繼承 RentState，補上子圖專用輸入、輸出與內部工作欄位）。"""

    # 總控圖 SupervisorState 可傳入、但 RentState 尚未開出的欄位（安全讀取）
    listing: Any
    location: list[float] | None
    data_conflicts: list[str]

    # 市場分析額外輸出欄位
    nearby_areas: list[dict]
    insufficient_sample: bool

    # 子圖內部流程控制欄位（不外漏至 RentState）
    _rings: int
    _months: int
    _room_type: str | None
    _room_type_relaxed: bool
    _allow_room_type_relax: bool
    _tighten_dispersion: bool
    _exclude_ids: list[str]
    _max_age_diff: int | None
    _no_location: bool
    _tool_error: str | None
    _insufficient: bool
    _raw_comparables: list[dict]
    _adjusted_comparables: list[dict]
    _estimate: RentEstimate | None
    _nearby_areas: list[dict]
    _logs: list[str]


def _extract_features(features: Any) -> tuple[dict[str, Any], list[str], dict[str, float]]:
    """從 PropertyFeatures 或 dict 萃取特徵純值、cited_features 清單與信心分數。"""
    values: dict[str, Any] = {}
    cited: list[str] = []
    confidences: dict[str, float] = {}
    if features is None:
        return values, cited, confidences
    for name in KNOWN_FEATURE_FIELDS:
        item = field_of(features, name)
        if item is None:
            continue
        if isinstance(item, dict) or hasattr(item, "value"):
            val = field_of(item, "value", item)
            conf = field_of(item, "confidence", 1.0)
        else:
            val = item
            conf = 1.0
        if val is not None:
            values[name] = val
            conf_val = float(conf) if conf is not None else 1.0
            confidences[name] = conf_val
            if conf_val >= MIN_FEATURE_CONFIDENCE:
                cited.append(name)
    return values, cited, confidences


def _extract_listing(listing: Any) -> dict[str, Any]:
    if listing is None:
        return {}
    return {
        "source_id": field_of(listing, "source_id"),
        "rent_ntd": field_of(listing, "rent_ntd"),
        "area_ping": field_of(listing, "area_ping"),
        "floor": field_of(listing, "floor"),
        "included_fees": field_of(listing, "included_fees") or [],
        "age_years": field_of(listing, "age_years"),
        "room_type": field_of(listing, "room_type"),
    }


def _resolve_target_features(
    features: Any, listing_dict: dict[str, Any]
) -> tuple[dict[str, Any], list[str], list[str]]:
    """合併空間鑑識特徵與刊登資料（特徵缺失或信心 < 0.5 時以 listing 備援）。"""
    values, cited, confidences = _extract_features(features)
    fallback_logs: list[str] = []

    fallback_pairs = (
        ("area_ping", "area_ping", "坪數", "坪"),
        ("housing_floor", "floor", "樓層", "樓"),
    )
    for feat_key, listing_key, label, unit in fallback_pairs:
        listing_val = listing_dict.get(listing_key)
        if listing_val is None:
            continue
        feat_val = values.get(feat_key)
        feat_conf = confidences.get(feat_key, 0.0)
        if feat_val is None or feat_conf < MIN_FEATURE_CONFIDENCE:
            reason = "空值" if feat_val is None else f"信心過低（{feat_conf:.2f}）"
            values[feat_key] = listing_val
            fallback_logs.append(
                f"{feat_key} 空間鑑識{reason}，改用刊登{label} {listing_val} {unit}"
            )

    return values, cited, fallback_logs


def _parse_date(value: Any) -> date | None:
    if value is None or isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _can_relax(state: MarketState) -> bool:
    rings = state.get("_rings", DEFAULT_START_RINGS)
    months = state.get("_months", DEFAULT_MONTHS)
    room_type = state.get("_room_type")
    allow_room = state.get("_allow_room_type_relax", True)
    return rings < MAX_H3_RINGS or months < RELAXED_MONTHS or (allow_room and room_type is not None)


def intake_node(state: MarketState) -> dict[str, Any]:
    """節點 1：讀取輸入欄位、檢查資料衝突，並初始化 H3 查詢條件。"""
    listing_dict = _extract_listing(state.get("listing"))
    feat_values, _, fallback_logs = _resolve_target_features(state.get("features"), listing_dict)
    room_type = listing_dict.get("room_type") or infer_room_type(
        feat_values.get("building_type"), feat_values.get("area_ping")
    )

    logs: list[str] = list(fallback_logs)
    for conflict in state.get("data_conflicts") or []:
        if any(kw in conflict for kw in CONFLICT_KEYWORDS):
            logs.append(f"資料衝突警示：{conflict}")

    return {
        "_rings": DEFAULT_START_RINGS,
        "_months": DEFAULT_MONTHS,
        "_room_type": room_type,
        "_room_type_relaxed": room_type is None,
        "_allow_room_type_relax": True,
        "_tighten_dispersion": False,
        "_exclude_ids": [],
        "_max_age_diff": None,
        "_no_location": False,
        "_tool_error": None,
        "_insufficient": False,
        "_raw_comparables": [],
        "_adjusted_comparables": [],
        "_estimate": None,
        "_nearby_areas": [],
        "_logs": logs,
    }


def route_after_intake(state: MarketState) -> str:
    """首次執行走零 LLM 路徑；被 Critic 退回且有指示時才進入 parse_feedback。"""
    has_feedback = bool(state.get("critic_feedback") or state.get("critic_notes"))
    return "parse_feedback" if has_feedback else "query_comparables"


def _try_parse_structured_notes(notes: list[Any]) -> CriticFeedbackFilters | None:
    """若 critic_notes 全部為結構化 dict 或 JSON 字串，直接解析而不呼叫 LLM。"""
    if not notes:
        return None
    exclude_ids: list[str] = []
    max_age_diff: int | None = None
    force_relax = False
    filter_keys = {"exclude_ids", "max_age_diff", "force_relax"}

    for item in notes:
        data: Any = item
        if isinstance(item, str):
            text = item.strip()
            if not text.startswith("{"):
                return None
            try:
                data = json.loads(text)
            except json.JSONDecodeError:
                return None
        if not isinstance(data, dict) or not (set(data) & filter_keys):
            return None
        if data.get("exclude_ids"):
            exclude_ids.extend(str(x) for x in data["exclude_ids"])
        if data.get("max_age_diff") is not None:
            diff = int(data["max_age_diff"])
            max_age_diff = diff if max_age_diff is None else min(max_age_diff, diff)
        if data.get("force_relax"):
            force_relax = True

    return CriticFeedbackFilters(
        exclude_ids=exclude_ids,
        max_age_diff=max_age_diff,
        force_relax=force_relax,
    )


def make_parse_feedback_node(llm: Any = None):
    """節點 2：優先解析結構化 critic_feedback / critic_notes（零 LLM）；否則呼叫 LLM。"""

    def parse_feedback_node(state: MarketState) -> dict[str, Any]:
        feedback = state.get("critic_feedback") or []
        notes = state.get("critic_notes") or []
        logs = list(state.get("_logs") or [])

        market_issues = [item for item in feedback if field_of(item, "target") == "market"]
        if market_issues:
            exclude_ids: list[str] = list(state.get("_exclude_ids") or [])
            force_relax = False
            tighten_dispersion = False
            for issue in market_issues:
                code = field_of(issue, "code")
                if code == "unknown_comparable":
                    exclude_ids.extend(
                        str(cid) for cid in (field_of(issue, "comparable_ids") or [])
                    )
                elif code == "too_few_comparables":
                    force_relax = True
                elif code == "high_dispersion":
                    tighten_dispersion = True

            updates: dict[str, Any] = {
                "_exclude_ids": exclude_ids,
                "_tighten_dispersion": tighten_dispersion,
            }
            if force_relax:
                updates["_rings"] = min(state.get("_rings", DEFAULT_START_RINGS) + 1, MAX_H3_RINGS)
            if tighten_dispersion:
                listing_dict = _extract_listing(state.get("listing"))
                feat_values, _, _ = _resolve_target_features(state.get("features"), listing_dict)
                strict_room = listing_dict.get("room_type") or infer_room_type(
                    feat_values.get("building_type"), feat_values.get("area_ping")
                )
                updates["_room_type"] = strict_room
                updates["_room_type_relaxed"] = False
                updates["_allow_room_type_relax"] = False
                logs.append(
                    f"依 Critic high_dispersion 收緊條件：鎖定房型「{strict_room or '不限'}」"
                    "不放寬，並將於計價前以 IQR 排除離群租金"
                )
            else:
                logs.append(f"依 Critic 結構化回饋套用過濾：exclude_ids={exclude_ids}")
            updates["_logs"] = logs
            return updates

        parsed = _try_parse_structured_notes(notes)
        if parsed is None:
            client = llm or get_llm()
            structured = client.with_structured_output(CriticFeedbackFilters)
            parsed = structured.invoke(
                [
                    SystemMessage(content=FEEDBACK_SYSTEM_PROMPT),
                    HumanMessage(content="\n".join(f"- {n}" for n in notes)),
                ]
            )
        updates = {
            "_exclude_ids": list(parsed.exclude_ids),
            "_max_age_diff": parsed.max_age_diff,
        }
        if parsed.force_relax:
            updates["_rings"] = min(state.get("_rings", DEFAULT_START_RINGS) + 1, MAX_H3_RINGS)
        logs.append(
            f"依 Critic 回饋套用過濾：exclude_ids={parsed.exclude_ids}, "
            f"max_age_diff={parsed.max_age_diff}"
        )
        updates["_logs"] = logs
        return updates

    return parse_feedback_node


def make_query_comparables_node(tools: MarketTools | None = None):
    """節點 3：透過 MCP 或本機工具查詢鄰近 H3 網格比較案例。"""

    def query_comparables_node(state: MarketState) -> dict[str, Any]:
        loc = state.get("location")
        logs = list(state.get("_logs") or [])
        if not isinstance(loc, (list, tuple)) or len(loc) != 2:
            logs.append("缺少有效目標座標，無法檢索鄰近比較案例")
            return {"_no_location": True, "_raw_comparables": [], "_logs": logs}

        lat, lng = float(loc[0]), float(loc[1])
        listing_dict = _extract_listing(state.get("listing"))
        feat_values, _, _ = _resolve_target_features(state.get("features"), listing_dict)
        client = tools or get_market_tools()
        try:
            rows = client.query_comparables(
                lat=lat,
                lng=lng,
                rings=state.get("_rings", DEFAULT_START_RINGS),
                months=state.get("_months", DEFAULT_MONTHS),
                room_type=state.get("_room_type"),
                exclude_ids=state.get("_exclude_ids") or None,
                max_age_diff=state.get("_max_age_diff"),
                target_age_years=listing_dict.get("age_years"),
                exclude_591_id=listing_dict.get("source_id"),
            )
        except MarketToolError as exc:
            err_msg = str(exc)
            logs.append(f"比較案例查詢工具失敗：{err_msg}")
            return {"_tool_error": err_msg, "_raw_comparables": [], "_logs": logs}

        filtered = filter_by_area(rows, feat_values.get("area_ping"))
        return {"_tool_error": None, "_raw_comparables": filtered, "_logs": logs}

    return query_comparables_node


def route_after_query(state: MarketState) -> str:
    """樣本 >= 5 進計價；缺座標、工具失敗或達放寬上限則 mark_insufficient；否則放寬。"""
    if len(state.get("_raw_comparables") or []) >= MIN_COMPARABLES_REQUIRED:
        return "adjust_and_price"
    if state.get("_no_location") or state.get("_tool_error") or not _can_relax(state):
        return "mark_insufficient"
    return "relax_criteria"


def relax_criteria_node(state: MarketState) -> dict[str, Any]:
    """節點 4：依序放寬 H3 圈數（每次 +1 圈）→ 查詢月數（12→24）→ 不限房型。"""
    count = len(state.get("_raw_comparables") or [])
    rings = state.get("_rings", DEFAULT_START_RINGS)
    months = state.get("_months", DEFAULT_MONTHS)
    room_type = state.get("_room_type")
    logs = list(state.get("_logs") or [])

    if rings < MAX_H3_RINGS:
        next_rings = rings + 1
        logs.append(
            f"H3 第 {rings} 圈（約 {rings * RING_STEP_M}m）僅 {count} 筆 → "
            f"放寬至第 {next_rings} 圈（約 {next_rings * RING_STEP_M}m）"
        )
        return {"_rings": next_rings, "_logs": logs}

    if months < RELAXED_MONTHS:
        logs.append(f"近 {months} 個月僅 {count} 筆 → 放寬時間窗至 {RELAXED_MONTHS} 個月")
        return {"_months": RELAXED_MONTHS, "_logs": logs}

    if room_type is not None and state.get("_allow_room_type_relax", True):
        logs.append(f"房型「{room_type}」僅 {count} 筆 → 放寬為不限相似房型")
        return {"_room_type": None, "_room_type_relaxed": True, "_logs": logs}

    return {"_logs": logs}


def mark_insufficient_node(state: MarketState) -> dict[str, Any]:
    """節點 5：達放寬上限仍不足 5 筆（或缺座標、工具失敗），標記樣本不足並產出低信心佔位估價。"""
    count = len(state.get("_raw_comparables") or [])
    logs = list(state.get("_logs") or [])
    tool_error = state.get("_tool_error")
    if tool_error:
        reasoning = f"市場資料查詢工具失敗（{tool_error}），無法取得比較案例"
    else:
        if not state.get("_no_location"):
            logs.append(
                f"查詢條件放寬至上限仍僅 {count} 筆（不足 {MIN_COMPARABLES_REQUIRED} 筆），"
                "標記樣本不足"
            )
        reasoning = "周邊比較案例樣本不足，不勉強產出失真估價"

    _, cited_features, _ = _extract_features(state.get("features"))
    estimate = RentEstimate(
        low=0,
        point=0,
        high=0,
        confidence=0.0,
        cited_features=cited_features,
        cited_comparables=[],
        reasoning=reasoning,
        insufficient_sample=True,
    )
    return {
        "_insufficient": True,
        "_adjusted_comparables": state.get("_raw_comparables") or [],
        "_estimate": estimate,
        "_logs": logs,
    }


def _summarize_adjustments(adjusted: list[dict[str, Any]]) -> list[str]:
    """從調整後案例的 adjustment_notes 萃取主要調整維度名稱。"""
    dimensions = (
        ("雜費", ("補齊未含雜費", "扣除已含雜費")),
        ("坪數", ("坪數差異",)),
        ("屋齡", ("屋齡差異",)),
        ("樓層", ("樓層差異",)),
        ("電梯", ("目標有電梯", "目標無電梯")),
        ("裝潢", ("裝潢差異",)),
    )
    found: list[str] = []
    for label, prefixes in dimensions:
        if any(
            any(note.startswith(p) for p in prefixes)
            for comp in adjusted
            for note in comp.get("adjustment_notes") or []
        ):
            found.append(label)
    return found


def adjust_and_price_node(state: MarketState) -> dict[str, Any]:
    """節點 6：呼叫 real_estate.py 純函式完成全包換算、特徵調整與分位數估算。"""
    listing_dict = _extract_listing(state.get("listing"))
    feat_values, cited_features, _ = _resolve_target_features(state.get("features"), listing_dict)
    raw_comps = state.get("_raw_comparables") or []

    adjusted = [adjust_comparable(c, feat_values, listing_dict) for c in raw_comps]
    logs = list(state.get("_logs") or [])
    confidence_cap: float | None = None

    if state.get("_tighten_dispersion"):
        cleaned = filter_rent_outliers(adjusted, rent_key="adjusted_rent")
        removed = len(adjusted) - len(cleaned)
        if len(cleaned) >= MIN_COMPARABLES_REQUIRED:
            adjusted = cleaned
            if removed > 0:
                logs.append(f"IQR 離群值過濾排除 {removed} 筆極端案例，剩餘 {len(adjusted)} 筆")
        else:
            confidence_cap = 0.45
            logs.append(
                f"IQR 排除離群值後僅剩 {len(cleaned)} 筆（不足 {MIN_COMPARABLES_REQUIRED} 筆），"
                "不再放寬並保留原樣本、調低信心"
            )

    adjusted_rents = [c["adjusted_rent"] for c in adjusted]
    est_range = estimate_rent_range(adjusted_rents)
    final_conf = (
        min(est_range.confidence, confidence_cap)
        if confidence_cap is not None
        else est_range.confidence
    )
    cv = compute_rent_cv(adjusted_rents)

    rings = state.get("_rings", DEFAULT_START_RINGS)
    months = state.get("_months", DEFAULT_MONTHS)
    room_type = state.get("_room_type") or "不限房型"
    relax_logs = [log for log in logs if "放寬" in log]
    top_factors = _summarize_adjustments(adjusted)

    relax_text = f"曾放寬條件（{'；'.join(relax_logs)}），" if relax_logs else "未放寬查詢條件，"
    factor_text = (
        f"主要調整項目包含{'、'.join(top_factors)}；" if top_factors else "案例條件與目標相近；"
    )
    cv_text = f"，調整後租金變異係數 CV={cv:.3f}" if cv is not None else ""
    reasoning = (
        f"依 H3 第 {rings} 圈（近 {months} 個月、{room_type}）"
        f"共 {len(adjusted)} 筆比較案例調整計算，"
        f"{relax_text}{factor_text}"
        f"估計合理月租區間 {est_range.low:,}～{est_range.high:,} 元/月"
        f"（點估計 {est_range.point:,} 元/月，信心 {final_conf:.2f}{cv_text}）。"
    )
    if cv is not None:
        logs.append(f"調整後租金變異係數 CV={cv:.3f}（共 {len(adjusted)} 筆）")

    estimate = RentEstimate(
        low=est_range.low,
        point=est_range.point,
        high=est_range.high,
        confidence=final_conf,
        cited_features=cited_features,
        cited_comparables=[c["id"] for c in adjusted],
        reasoning=reasoning,
        insufficient_sample=est_range.insufficient_sample,
    )
    return {
        "_insufficient": est_range.insufficient_sample,
        "_adjusted_comparables": adjusted,
        "_estimate": estimate,
        "_logs": logs,
    }


def make_analyze_alternatives_node(tools: MarketTools | None = None):
    """節點 7：查詢周邊生活圈同類房型租金中位數，填入 nearby_areas。"""

    def analyze_alternatives_node(state: MarketState) -> dict[str, Any]:
        loc = state.get("location")
        if not isinstance(loc, (list, tuple)) or len(loc) != 2:
            return {"_nearby_areas": []}
        client = tools or get_market_tools()
        try:
            areas = client.query_nearby_areas(
                lat=float(loc[0]),
                lng=float(loc[1]),
                room_type=state.get("_room_type"),
            )
        except MarketToolError:
            areas = []
        return {"_nearby_areas": areas}

    return analyze_alternatives_node


def respond_node(state: MarketState) -> dict[str, Any]:
    """節點 8：組裝 Pydantic 輸出並寫回 State，結束子圖交棒給 3_critic。"""
    adjusted = state.get("_adjusted_comparables") or []
    comparables = [
        Comparable(
            id=str(c["id"]),
            source="實價登錄" if c.get("source") == "實價登錄" else "591",
            rent=int(c["rent"]),
            area_ping=c.get("area_ping"),
            distance_m=c.get("distance_m"),
            deal_date=_parse_date(c.get("deal_date")),
            building_age_years=c.get("building_age_years"),
            floor=c.get("floor"),
            room_type=c.get("room_type"),
            adjusted_rent=c.get("adjusted_rent"),
            adjustment_notes=list(c.get("adjustment_notes") or []),
        )
        for c in adjusted
    ]
    return {
        "comparables": comparables,
        "estimate": state.get("_estimate"),
        "query_log": list(state.get("_logs") or []),
        "nearby_areas": list(state.get("_nearby_areas") or []),
        "insufficient_sample": bool(state.get("_insufficient", False)),
    }


def build_market_graph(tools: MarketTools | None = None, llm: Any = None):
    """建立市場分析 Agent 的 8 節點子圖（支援注入測試替身）。"""
    builder = StateGraph(MarketState)

    builder.add_node("intake", intake_node)
    builder.add_node("parse_feedback", make_parse_feedback_node(llm))
    builder.add_node("query_comparables", make_query_comparables_node(tools))
    builder.add_node("relax_criteria", relax_criteria_node)
    builder.add_node("mark_insufficient", mark_insufficient_node)
    builder.add_node("adjust_and_price", adjust_and_price_node)
    builder.add_node("analyze_alternatives", make_analyze_alternatives_node(tools))
    builder.add_node("respond", respond_node)

    builder.add_edge(START, "intake")
    builder.add_conditional_edges(
        "intake", route_after_intake, ["parse_feedback", "query_comparables"]
    )
    builder.add_edge("parse_feedback", "query_comparables")
    builder.add_conditional_edges(
        "query_comparables",
        route_after_query,
        ["adjust_and_price", "relax_criteria", "mark_insufficient"],
    )
    builder.add_edge("relax_criteria", "query_comparables")
    builder.add_edge("mark_insufficient", "respond")
    builder.add_edge("adjust_and_price", "analyze_alternatives")
    builder.add_edge("analyze_alternatives", "respond")
    builder.add_edge("respond", END)

    return builder.compile()


market_graph = build_market_graph()
