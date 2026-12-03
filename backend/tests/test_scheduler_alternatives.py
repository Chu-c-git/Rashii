"""行程管家替代方案試算的測試（會實際呼叫 OR-Tools）。"""

from app.agents.scheduler.alternatives import (
    Stop,
    TripRequest,
    plan_trip,
    reschedule_sensitivity,
)
from app.tools.route_solver import Visit, hhmm_to_minute

# 文山區附近的約略座標（只用於測試）
START = (24.99, 121.54)
NEAR = (25.00, 121.55)  # 離出發點近
FAR = (25.03, 121.56)  # 搭大眾運輸從 NEAR 過去約 24 分鐘，開車約 14 分鐘


def kinds(plan):
    return [a.kind for a in plan.alternatives]


def test_no_alternatives_when_everything_fits():
    req = TripRequest(
        start=START,
        start_minute=hhmm_to_minute("13:00"),
        day_end_minute=hhmm_to_minute("18:00"),
        stops=[
            Stop(Visit("A", hhmm_to_minute("13:00"), hhmm_to_minute("17:00")), NEAR),
            Stop(Visit("B", hhmm_to_minute("13:00"), hhmm_to_minute("17:00")), FAR),
        ],
    )
    plan = plan_trip(req)
    assert plan.base.feasible
    assert plan.alternatives == []


def test_taxi_helps_when_transit_is_too_slow():
    # 看完 A 13:30 出發；B 只能 13:45~13:50 開始看：大眾運輸趕不上，開車來得及
    req = TripRequest(
        start=START,
        start_minute=hhmm_to_minute("12:40"),
        day_end_minute=hhmm_to_minute("18:00"),
        stops=[
            Stop(Visit("A", hhmm_to_minute("13:00"), hhmm_to_minute("13:05")), NEAR),
            Stop(Visit("B", hhmm_to_minute("13:45"), hhmm_to_minute("13:50")), FAR),
        ],
    )
    plan = plan_trip(req)

    assert not plan.base.feasible
    assert set(kinds(plan)) == {"drop", "taxi", "reschedule", "split_days"}

    taxi = next(a for a in plan.alternatives if a.kind == "taxi")
    assert taxi.schedule.feasible
    assert taxi.cost.extra_money_ntd > 0  # 計程車比大眾運輸貴

    reschedule = next(a for a in plan.alternatives if a.kind == "reschedule")
    (moved_id,) = reschedule.reschedule_suggestions
    assert moved_id in plan.base.conflicts
    assert reschedule.schedule.feasible

    totals = [a.cost.total_ntd for a in plan.alternatives]
    assert totals == sorted(totals)  # 依總代價由低到高


def test_taxi_is_not_offered_when_it_cannot_help():
    # 兩間都只能 14:00~14:05 開始看，每間 20 分鐘：交通再快也排不進，計程車沒有幫助
    req = TripRequest(
        start=START,
        start_minute=hhmm_to_minute("13:30"),
        day_end_minute=hhmm_to_minute("18:00"),
        stops=[
            Stop(
                Visit("must", hhmm_to_minute("14:00"), hhmm_to_minute("14:05"), priority=10), NEAR
            ),
            Stop(Visit("optional", hhmm_to_minute("14:00"), hhmm_to_minute("14:05")), FAR),
        ],
    )
    plan = plan_trip(req)

    assert "taxi" not in kinds(plan)
    drop = next(a for a in plan.alternatives if a.kind == "drop")
    assert drop.schedule.conflicts == ["optional"]  # 剔除的是優先度低的
    split = next(a for a in plan.alternatives if a.kind == "split_days")
    assert split.second_day is not None
    assert split.second_day.order == ["optional"]
    reschedule = next(a for a in plan.alternatives if a.kind == "reschedule")
    assert reschedule.reschedule_suggestions["optional"] >= hhmm_to_minute("14:20")


def test_no_taxi_alternative_when_already_driving():
    req = TripRequest(
        start=START,
        start_minute=hhmm_to_minute("13:30"),
        day_end_minute=hhmm_to_minute("18:00"),
        mode="driving",
        stops=[
            Stop(Visit("A", hhmm_to_minute("14:00"), hhmm_to_minute("14:05")), NEAR),
            Stop(Visit("B", hhmm_to_minute("14:00"), hhmm_to_minute("14:05")), FAR),
        ],
    )
    assert "taxi" not in kinds(plan_trip(req))


def test_dropping_a_must_see_listing_costs_more():
    req = TripRequest(
        start=START,
        start_minute=hhmm_to_minute("13:00"),
        day_end_minute=hhmm_to_minute("18:00"),
        stops=[
            Stop(Visit("must", 840, 900, priority=10), NEAR),
            Stop(Visit("normal", 840, 900), NEAR),
        ],
    )
    values = plan_trip(req).listing_values_ntd
    assert values["must"] == 10 * values["normal"]


def test_sensitivity_reports_best_option_per_scenario():
    req = TripRequest(
        start=START,
        start_minute=hhmm_to_minute("12:40"),
        day_end_minute=hhmm_to_minute("18:00"),
        stops=[
            Stop(Visit("A", hhmm_to_minute("13:00"), hhmm_to_minute("13:05")), NEAR),
            Stop(Visit("B", hhmm_to_minute("13:45"), hhmm_to_minute("13:50")), FAR),
        ],
    )
    plan = plan_trip(req)
    result = reschedule_sensitivity(plan, req.hourly_wage_ntd)

    assert set(result) == {"optimistic", "default", "pessimistic"}
    assert set(result.values()) <= set(kinds(plan))
    # 改約毫無成本時，改約（不必放棄、也不必多跑一天）應該最划算
    assert result["optimistic"] == "reschedule"
