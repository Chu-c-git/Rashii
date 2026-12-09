"""行程管家：排不進時，實際試算各種替代方案並計算總代價（報告表 8「自主決策點」）。

這裡全部是確定性的計算，不呼叫 LLM：
  - 每個方案都真的重新呼叫 route_solver 排一次，而不是讓 LLM 憑感覺猜
  - 代價由 tools/schedule_cost.py 計算，參數依據寫在該檔案開頭
LLM 之後只負責：向使用者說明取捨、擬改約訊息草稿。

四種方案：
  taxi        改搭計程車：用開車的交通時間重排，多付車資、省時間
  drop        剔除物件：直接採用求解器剔除優先度最低物件的結果
  reschedule  提議改約：把衝突物件的時段放寬到使用者當天可用的整段時間，找出可行的新時間
  split_days  拆成兩天：今天看排得進的，衝突物件另一天再看

費用假設：base 交通方式為 driving 時視為自行開車／騎車，燃料費不計。
"""

from dataclasses import dataclass, field, replace
from typing import Literal

from app.agents.scheduler.tool_client import LocalSchedulingTools, SchedulingTools
from app.tools.fares import is_night, taxi_fare, transit_fare
from app.tools.maps import (
    DETOUR_FACTOR,
    LatLng,
    TravelMode,
    estimate_travel_minutes,
    haversine_km,
)
from app.tools.route_solver import ScheduleResult, Visit, minute_to_hhmm
from app.tools.schedule_cost import (
    DEFAULT_HOURLY_WAGE_NTD,
    LANDLORD_REFUSAL_RATE,
    RESCHEDULE_EFFORT_MINUTES,
    CostBreakdown,
    reschedule_cost_ntd,
    revisit_cost_ntd,
    score_alternative,
)

AlternativeKind = Literal["taxi", "drop", "reschedule", "split_days"]
SUGGESTION_STEP_MINUTES = 5  # 給房東的建議時間取整到 5 分鐘


@dataclass
class Stop:
    visit: Visit
    location: LatLng  # 物件的 (緯度, 經度)


@dataclass
class TripRequest:
    start: LatLng  # 出發地（看完也回到這裡）
    start_minute: int  # 出發時間（當天第幾分鐘）
    day_end_minute: int  # 使用者當天最晚可以看房到幾點（分鐘）
    stops: list[Stop]
    mode: TravelMode = "transit"
    buffer: int = 10  # 每間之間的緩衝分鐘數
    hourly_wage_ntd: float = DEFAULT_HOURLY_WAGE_NTD  # 時薪（元／小時），來自長期記憶
    allow_taxi: bool = True
    allow_split_days: bool = True  # 使用者是否能改天再來（例如這週只有週六有空就不行）
    tools: SchedulingTools | None = None  # 排程工具（MCP 或本機版），None 時用本機版
    departure_time: str | None = None  # 出發時間（RFC 3339），查大眾運輸班次用；None 為查詢當下
    titles: dict[str, str] = field(default_factory=dict)  # 物件編號 → 給使用者看的名稱


@dataclass
class Alternative:
    kind: AlternativeKind
    summary: str  # 給使用者看的一句話說明（事實陳述，由程式產生）
    schedule: ScheduleResult  # 這個方案下（第一天）的行程
    cost: CostBreakdown
    second_day: ScheduleResult | None = None  # 只有 split_days 會用到
    reschedule_suggestions: dict[str, int] = field(default_factory=dict)  # 物件 → 建議時間（分鐘）
    # 改約物件的價值（元），敏感度分析用
    rescheduled_values_ntd: dict[str, float] = field(default_factory=dict)


@dataclass
class TripPlan:
    base: ScheduleResult  # 原方案（使用者指定的交通方式）
    alternatives: list[Alternative]  # 依總代價由低到高排序；base 全部排得進時為空
    listing_values_ntd: dict[str, float] = field(default_factory=dict)  # 每間物件的價值（元）


# ---------- 內部計算 ----------


def _locations(req: TripRequest) -> dict[str, LatLng]:
    return {s.visit.listing_id: s.location for s in req.stops}


def _solve(req: TripRequest, visits: list[Visit], mode: TravelMode) -> ScheduleResult:
    """排一次路線。交通時間與排程都交給 SchedulingTools（MCP 或本機版）。"""
    tools = req.tools or LocalSchedulingTools()
    loc = _locations(req)
    stops = [loc[v.listing_id] for v in visits]
    matrix = tools.travel_matrix(req.start, stops, mode, req.departure_time)
    return tools.solve_route(visits, matrix, req.start_minute, req.buffer)


def _mode_fare(mode: TravelMode, legs: int) -> int:
    return transit_fare(legs) if mode == "transit" else 0


def _listing_values(req: TripRequest) -> dict[str, float]:
    """每間物件的價值（元）＝優先度 × 改天專程去看它的成本（來回交通時間與票價）。"""
    values = {}
    for stop in req.stops:
        minutes = 2 * estimate_travel_minutes(req.start, stop.location, req.mode)
        fare = _mode_fare(req.mode, 2)
        values[stop.visit.listing_id] = stop.visit.priority * revisit_cost_ntd(
            minutes, fare, req.hourly_wage_ntd
        )
    return values


def _dropped_value(values: dict[str, float], result: ScheduleResult) -> float:
    return sum(values[listing_id] for listing_id in result.conflicts)


def _round_trip_minutes(req: TripRequest, result: ScheduleResult, mode: TravelMode) -> int:
    """路線總交通時間，加上從最後一間回到出發地。"""
    if not result.order:
        return 0
    last = _locations(req)[result.order[-1]]
    return result.total_travel_minutes + estimate_travel_minutes(last, req.start, mode)


def _taxi_fare_for_route(req: TripRequest, result: ScheduleResult) -> int:
    loc = _locations(req)
    points = [req.start, *(loc[listing_id] for listing_id in result.order)]
    night = is_night(req.start_minute)
    return sum(
        taxi_fare(haversine_km(points[i], points[i + 1]) * DETOUR_FACTOR, night=night)
        for i in range(len(points) - 1)
    )


def _names(listing_ids: list[str], titles: dict[str, str] | None = None) -> str:
    """方案說明是給使用者看的：有名稱就用名稱，沒有才用物件編號。"""
    return "、".join((titles or {}).get(lid, lid) for lid in listing_ids)


def _reschedule_total(
    values: dict[str, float],
    listing_ids: list[str],
    wage: float,
    effort_minutes: float,
    refusal_rate: float,
) -> float:
    return sum(
        reschedule_cost_ntd(values[lid], wage, effort_minutes, refusal_rate) for lid in listing_ids
    )


def _round_suggestions(
    req: TripRequest,
    widened: list[Visit],
    moved: ScheduleResult,
    suggestions: dict[str, int],
) -> tuple[ScheduleResult, dict[str, int]]:
    """把建議時間往後取整到 5 分鐘（14:34 → 14:35），並用取整後的時間重排一次確認仍可行。

    重排後若反而有物件排不進，就保留原本的精確時間，確保訊息與行程表一致。
    """
    latest = {v.listing_id: v.latest for v in widened}
    rounded = {}
    for lid, t in suggestions.items():
        r = -(-t // SUGGESTION_STEP_MINUTES) * SUGGESTION_STEP_MINUTES
        rounded[lid] = r if r <= latest[lid] else t  # 取整後超出可用時間就不取整
    fixed = [
        replace(v, earliest=rounded[v.listing_id], latest=rounded[v.listing_id])
        if v.listing_id in rounded
        else v
        for v in widened
    ]
    check = _solve(req, fixed, req.mode)
    if len(check.conflicts) <= len(moved.conflicts) and all(
        lid in check.arrival for lid in rounded
    ):
        return check, rounded
    return moved, suggestions


# ---------- 主要函式 ----------


def plan_trip(req: TripRequest) -> TripPlan:
    """排原方案；排不進時試算四種替代方案，依總代價排序。"""
    visits = [s.visit for s in req.stops]
    base = _solve(req, visits, req.mode)
    values = _listing_values(req)
    if base.feasible:
        # 還沒約時間的物件：建議時間取整到 5 分鐘並重新驗證，讓行程表與給房東的邀約時間一致
        open_slots = {
            v.listing_id: base.arrival[v.listing_id]
            for v in visits
            if v.earliest != v.latest and v.listing_id in base.arrival
        }
        if open_slots:
            rounded, _ = _round_suggestions(req, visits, base, open_slots)
            if rounded.feasible:
                base = rounded
        return TripPlan(base=base, alternatives=[], listing_values_ntd=values)
    names = req.titles

    base_fare = _mode_fare(req.mode, len(base.order))
    wage = req.hourly_wage_ntd
    alternatives: list[Alternative] = []

    # --- drop：剔除優先度最低的物件（求解器已經算好）---
    alternatives.append(
        Alternative(
            kind="drop",
            summary=f"不看 {_names(base.conflicts, names)}，其餘照原本的交通方式排。",
            schedule=base,
            cost=score_alternative(0, 0, wage, dropped_value_ntd=_dropped_value(values, base)),
        )
    )

    # --- taxi：改搭計程車重排，只有在能少放棄物件時才提出 ---
    if req.allow_taxi and req.mode != "driving":
        taxi = _solve(req, visits, "driving")
        if _dropped_value(values, taxi) < _dropped_value(values, base):
            fare = _taxi_fare_for_route(req, taxi)
            dropped_note = f"，仍需放棄 {_names(taxi.conflicts, names)}" if taxi.conflicts else ""
            alternatives.append(
                Alternative(
                    kind="taxi",
                    summary=f"全程改搭計程車，車資約 {fare} 元{dropped_note}。",
                    schedule=taxi,
                    cost=score_alternative(
                        fare - base_fare,
                        taxi.total_travel_minutes - base.total_travel_minutes,
                        wage,
                        dropped_value_ntd=_dropped_value(values, taxi),
                    ),
                )
            )

    # --- reschedule：把衝突物件的時段放寬，找出可以提議給房東的新時間 ---
    conflicted = set(base.conflicts)
    widened = [
        replace(
            v,
            earliest=req.start_minute,
            latest=max(req.start_minute, req.day_end_minute - v.duration),
        )
        if v.listing_id in conflicted
        else v
        for v in visits
    ]
    moved = _solve(req, widened, req.mode)
    suggestions = {lid: moved.arrival[lid] for lid in base.conflicts if lid in moved.arrival}
    if suggestions:
        moved, suggestions = _round_suggestions(req, widened, moved, suggestions)
    if suggestions:
        text = "、".join(
            f"{names.get(lid, lid)} 改約 {minute_to_hhmm(t)}" for lid, t in suggestions.items()
        )
        alternatives.append(
            Alternative(
                kind="reschedule",
                summary=f"請房東改時間：{text}（需房東同意）。",
                schedule=moved,
                reschedule_suggestions=suggestions,
                rescheduled_values_ntd={lid: values[lid] for lid in suggestions},
                cost=score_alternative(
                    _mode_fare(req.mode, len(moved.order)) - base_fare,
                    moved.total_travel_minutes - base.total_travel_minutes,
                    wage,
                    dropped_value_ntd=_dropped_value(values, moved),
                    reschedule_ntd=_reschedule_total(
                        values,
                        list(suggestions),
                        wage,
                        RESCHEDULE_EFFORT_MINUTES,
                        LANDLORD_REFUSAL_RATE,
                    ),
                ),
            )
        )

    # --- split_days：衝突物件另一天再看（假設房東另一天同時段也可以）---
    second = (
        _solve(req, [v for v in visits if v.listing_id in conflicted], req.mode)
        if req.allow_split_days
        else ScheduleResult(feasible=False)
    )
    if second.order:
        alternatives.append(
            Alternative(
                kind="split_days",
                summary=(
                    f"今天先看排得進的，{_names(second.order, names)} 改天再看"
                    + (
                        f"；{_names(second.conflicts, names)} 兩天都排不進，只能放棄。"
                        if second.conflicts
                        else "。"
                    )
                ),
                schedule=base,
                second_day=second,
                cost=score_alternative(
                    _mode_fare(req.mode, len(second.order) + 1),  # 含回程
                    _round_trip_minutes(req, second, req.mode),
                    wage,
                    dropped_value_ntd=_dropped_value(values, second),
                ),
            )
        )

    alternatives.sort(key=lambda a: a.cost.total_ntd)
    return TripPlan(base=base, alternatives=alternatives, listing_values_ntd=values)


def best_kind_under(
    plan: TripPlan, wage: float, effort_minutes: float, refusal_rate: float
) -> AlternativeKind | None:
    """在指定的改約假設下，總代價最低的是哪一種方案（敏感度分析用，不重新排程）。"""
    if not plan.alternatives:
        return None

    def total(alt: Alternative) -> float:
        if alt.kind != "reschedule":
            return alt.cost.total_ntd
        base_part = alt.cost.total_ntd - alt.cost.reschedule_cost_ntd
        return base_part + _reschedule_total(
            alt.rescheduled_values_ntd,
            list(alt.rescheduled_values_ntd),
            wage,
            effort_minutes,
            refusal_rate,
        )

    return min(plan.alternatives, key=total).kind


def reschedule_sensitivity(plan: TripPlan, wage: float) -> dict[str, AlternativeKind | None]:
    """改約假設（溝通時間、房東拒絕機率）從樂觀到悲觀時，推薦方案會不會改變。

    回傳三種情境下的最佳方案；三者相同代表結論不受這兩個假設影響。
    """
    return {
        "optimistic": best_kind_under(plan, wage, effort_minutes=0, refusal_rate=0.0),
        "default": best_kind_under(
            plan, wage, effort_minutes=RESCHEDULE_EFFORT_MINUTES, refusal_rate=LANDLORD_REFUSAL_RATE
        ),
        "pessimistic": best_kind_under(plan, wage, effort_minutes=30, refusal_rate=1.0),
    }
