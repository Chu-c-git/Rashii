"""route_solver 的測試：可行、等待、時段決定順序、衝突剔除、優先度，以及與暴力解對照。"""

import itertools
import random

import pytest

from app.tools.route_solver import (
    Visit,
    hhmm_to_minute,
    minute_to_hhmm,
    solve_viewing_route,
)


def uniform_matrix(n_visits: int, minutes: int) -> list[list[int]]:
    """所有節點兩兩之間都是同樣的交通時間。"""
    size = n_visits + 1
    return [[0 if i == j else minutes for j in range(size)] for i in range(size)]


def assert_schedule_respects_constraints(visits, travel, start, buffer, result):
    """檢查：每間都在時段內開始看房，而且前後站之間的時間來得及。"""
    by_id = {v.listing_id: (node, v) for node, v in enumerate(visits, start=1)}
    previous_node, ready_at = 0, start  # ready_at：可以從上一站出發的時間
    for listing_id in result.order:
        node, visit = by_id[listing_id]
        begin = result.arrival[listing_id]
        assert visit.earliest <= begin <= visit.latest
        assert begin >= ready_at + travel[previous_node][node]
        previous_node, ready_at = node, begin + visit.duration + buffer


def brute_force_feasible(visits, travel, start, buffer) -> bool:
    """暴力列舉所有看房順序，判斷是否存在能全部排進的路線（只用於小規模對照）。"""
    for perm in itertools.permutations(range(1, len(visits) + 1)):
        now, previous, ok = start, 0, True
        for node in perm:
            visit = visits[node - 1]
            arrive = now + travel[previous][node]
            begin = max(arrive, visit.earliest)  # 太早到就在門口等
            if begin > visit.latest:
                ok = False
                break
            now, previous = begin + visit.duration + buffer, node
        if ok:
            return True
    return False


# ---------- 時間轉換 ----------


def test_time_conversion_round_trip():
    assert hhmm_to_minute("14:30") == 870
    assert minute_to_hhmm(870) == "14:30"
    assert minute_to_hhmm(hhmm_to_minute("09:05")) == "09:05"


def test_time_conversion_rejects_out_of_range():
    with pytest.raises(ValueError):
        hhmm_to_minute("25:00")
    with pytest.raises(ValueError):
        minute_to_hhmm(-1)


# ---------- 基本情境 ----------


def test_no_visits_is_trivially_feasible():
    result = solve_viewing_route([], [[0]], start_minute=540)
    assert result.feasible
    assert result.order == []


def test_all_visits_fit_with_wide_windows():
    visits = [
        Visit("A", hhmm_to_minute("13:00"), hhmm_to_minute("17:00")),
        Visit("B", hhmm_to_minute("13:00"), hhmm_to_minute("17:00")),
        Visit("C", hhmm_to_minute("13:00"), hhmm_to_minute("17:00")),
    ]
    travel = uniform_matrix(3, 15)
    start = hhmm_to_minute("12:40")
    result = solve_viewing_route(visits, travel, start, buffer=10)

    assert result.feasible
    assert sorted(result.order) == ["A", "B", "C"]
    assert result.conflicts == []
    assert result.total_travel_minutes == 45
    assert_schedule_respects_constraints(visits, travel, start, 10, result)


def test_waits_when_arriving_before_window_opens():
    visits = [Visit("A", hhmm_to_minute("14:00"), hhmm_to_minute("15:00"))]
    result = solve_viewing_route(visits, uniform_matrix(1, 10), hhmm_to_minute("09:00"))
    assert result.feasible
    assert result.arrival["A"] == hhmm_to_minute("14:00")


def test_time_windows_decide_the_order():
    # 交通矩陣讓 C→B→A 最近，但時段只允許 A→B→C
    visits = [
        Visit("A", hhmm_to_minute("13:00"), hhmm_to_minute("13:30")),
        Visit("B", hhmm_to_minute("14:00"), hhmm_to_minute("14:30")),
        Visit("C", hhmm_to_minute("15:00"), hhmm_to_minute("15:30")),
    ]
    travel = [
        [0, 30, 30, 5],
        [30, 0, 5, 30],
        [30, 5, 0, 5],
        [5, 30, 5, 0],
    ]
    start = hhmm_to_minute("12:00")
    result = solve_viewing_route(visits, travel, start)
    assert result.feasible
    assert result.order == ["A", "B", "C"]
    assert_schedule_respects_constraints(visits, travel, start, 10, result)


def test_buffer_is_respected_between_visits():
    # A 看 20 分 + 緩衝 10 分 + 交通 10 分 → B 最早 13:40 開始
    visits = [
        Visit("A", hhmm_to_minute("13:00"), hhmm_to_minute("13:00")),
        Visit("B", hhmm_to_minute("13:00"), hhmm_to_minute("16:00")),
    ]
    result = solve_viewing_route(visits, uniform_matrix(2, 10), hhmm_to_minute("12:50"))
    assert result.order == ["A", "B"]
    assert result.arrival["B"] == hhmm_to_minute("13:40")


# ---------- 衝突與剔除 ----------


def test_conflicting_windows_drop_one_visit():
    # 兩間都只能在 14:00~14:05 開始看，每間要 20 分鐘 → 一定有一間排不進
    visits = [
        Visit("A", hhmm_to_minute("14:00"), hhmm_to_minute("14:05")),
        Visit("B", hhmm_to_minute("14:00"), hhmm_to_minute("14:05")),
    ]
    result = solve_viewing_route(visits, uniform_matrix(2, 10), hhmm_to_minute("13:30"))
    assert not result.feasible
    assert len(result.conflicts) == 1
    assert len(result.order) == 1


def test_lower_priority_visit_is_dropped_first():
    visits = [
        Visit("must_see", hhmm_to_minute("14:00"), hhmm_to_minute("14:05"), priority=10),
        Visit("optional", hhmm_to_minute("14:00"), hhmm_to_minute("14:05"), priority=1),
    ]
    result = solve_viewing_route(visits, uniform_matrix(2, 10), hhmm_to_minute("13:30"))
    assert result.order == ["must_see"]
    assert result.conflicts == ["optional"]


def test_visit_whose_window_already_passed_is_dropped():
    visits = [
        Visit("late", hhmm_to_minute("10:00"), hhmm_to_minute("10:30")),
        Visit("ok", hhmm_to_minute("14:00"), hhmm_to_minute("16:00")),
    ]
    result = solve_viewing_route(visits, uniform_matrix(2, 10), hhmm_to_minute("13:00"))
    assert result.conflicts == ["late"]
    assert result.order == ["ok"]


# ---------- 輸入檢查 ----------


def test_rejects_matrix_with_wrong_size():
    visits = [Visit("A", 600, 700)]
    with pytest.raises(ValueError):
        solve_viewing_route(visits, uniform_matrix(2, 10), 540)


def test_rejects_window_that_ends_before_it_starts():
    visits = [Visit("A", 700, 600)]
    with pytest.raises(ValueError):
        solve_viewing_route(visits, uniform_matrix(1, 10), 540)


# ---------- 與暴力解對照 ----------


@pytest.mark.parametrize("seed", range(12))
def test_feasibility_matches_brute_force(seed):
    """隨機產生 4 間物件的情境，OR-Tools 判斷「能否全部排進」要和暴力列舉一致。"""
    rng = random.Random(seed)
    n = 4
    visits = []
    for i in range(n):
        earliest = rng.randrange(780, 960, 10)  # 13:00 ~ 15:50
        visits.append(Visit(f"L{i}", earliest, earliest + rng.choice([0, 15, 30, 60])))
    size = n + 1
    travel = [[0] * size for _ in range(size)]
    for i in range(size):
        for j in range(i + 1, size):
            travel[i][j] = travel[j][i] = rng.randint(5, 30)
    start = 750  # 12:30

    result = solve_viewing_route(visits, travel, start, buffer=10, time_limit_ms=300)

    assert result.feasible == brute_force_feasible(visits, travel, start, 10)
    assert_schedule_respects_constraints(visits, travel, start, 10, result)
