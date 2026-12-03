"""Route_Solver：OR-Tools 帶時間窗的路徑排程（VRPTW，單車）。

設計重點：
- 節點 0 是出發點，1..n 依序對應 visits；看完最後一間就結束，不需要回到出發點。
- 時間單位一律是「當天第幾分鐘」（例：14:00 → 840），可用 hhmm_to_minute / minute_to_hhmm 轉換。
- 每個物件都允許被「放棄」，但要付出懲罰（AddDisjunction）：
    懲罰 = DROP_PENALTY_BASE × 優先度
  懲罰遠大於一天內可能的交通分鐘數，所以：
    * 全部排得進 → 求解器一定不會放棄任何物件（feasible=True）
    * 排不進 → 求解器放棄「造成衝突、且優先度總和最低」的物件，列在 conflicts
  這正好對應報告中的替代方案 B「剔除優先度最低的物件」，也是行程管家 Agent 診斷衝突的依據。
"""

from dataclasses import dataclass, field

from ortools.constraint_solver import pywrapcp, routing_enums_pb2

DAY_END_MINUTE = 24 * 60  # 時間軸上限（分鐘）
DROP_PENALTY_BASE = 100_000  # 放棄一間物件的基本懲罰，需遠大於一天的總交通分鐘數


@dataclass
class Visit:
    listing_id: str
    earliest: int  # 房東可看時段起點，當天第幾分鐘（例：14:00 → 840）
    latest: int  # 最晚抵達時間（分鐘）
    duration: int = 20  # 看房停留分鐘數
    priority: int = 1  # 優先度：1 為一般，數字越大越不想被剔除（必看物件可設 10）


@dataclass
class ScheduleResult:
    feasible: bool  # 所有物件都排進去才是 True
    order: list[str] = field(default_factory=list)  # 看房順序（listing_id）
    arrival: dict[str, int] = field(default_factory=dict)  # 每間開始看房的時間（分鐘）
    conflicts: list[str] = field(default_factory=list)  # 排不進、被剔除的物件
    total_travel_minutes: int = 0  # 路線總交通時間（分鐘，不含停留與等待）


def hhmm_to_minute(hhmm: str) -> int:
    """'14:30' → 870。"""
    hours, minutes = hhmm.strip().split(":")
    value = int(hours) * 60 + int(minutes)
    if not 0 <= value <= DAY_END_MINUTE:
        raise ValueError(f"時間超出一天範圍：{hhmm}")
    return value


def minute_to_hhmm(minute: int) -> str:
    """870 → '14:30'。"""
    if not 0 <= minute <= DAY_END_MINUTE:
        raise ValueError(f"分鐘數超出一天範圍：{minute}")
    return f"{minute // 60:02d}:{minute % 60:02d}"


def _validate(visits: list[Visit], travel_minutes: list[list[int]], start_minute: int) -> None:
    size = len(visits) + 1
    if len(travel_minutes) != size or any(len(row) != size for row in travel_minutes):
        raise ValueError(f"travel_minutes 必須是 {size}×{size} 矩陣（節點 0 為出發點）")
    if any(value < 0 for row in travel_minutes for value in row):
        raise ValueError("交通時間不可為負數")
    if not 0 <= start_minute <= DAY_END_MINUTE:
        raise ValueError("start_minute 超出一天範圍")
    for visit in visits:
        if visit.earliest > visit.latest:
            raise ValueError(f"{visit.listing_id} 的時段起點晚於終點")
        if visit.duration < 0 or visit.priority < 1:
            raise ValueError(f"{visit.listing_id} 的停留時間或優先度不合法")


def solve_viewing_route(
    visits: list[Visit],
    travel_minutes: list[list[int]],
    start_minute: int,
    buffer: int = 10,
    time_limit_ms: int = 1000,
) -> ScheduleResult:
    """排出一日看房路線。

    travel_minutes[i][j]：節點 i → j 的交通分鐘數，節點 0 是出發點，1..n 對應 visits。
    buffer：每看完一間、出發前往下一間之前預留的緩衝分鐘數（找路、和房東多聊幾句）。
    time_limit_ms：求解時間上限（毫秒）。一天 6 間以內的規模，通常不到 1 秒就找到最佳解。
    """
    _validate(visits, travel_minutes, start_minute)
    if not visits:
        return ScheduleResult(feasible=True)

    manager = pywrapcp.RoutingIndexManager(len(travel_minutes), 1, 0)
    routing = pywrapcp.RoutingModel(manager)

    def travel_callback(from_index: int, to_index: int) -> int:
        """只算交通時間，作為最佳化目標（總交通時間越短越好）。"""
        from_node = manager.IndexToNode(from_index)
        to_node = manager.IndexToNode(to_index)
        if to_node == 0:  # 回到出發點不計：看完最後一間就結束
            return 0
        return travel_minutes[from_node][to_node]

    def time_callback(from_index: int, to_index: int) -> int:
        """時間維度：上一站停留 + 緩衝 + 交通。"""
        from_node = manager.IndexToNode(from_index)
        to_node = manager.IndexToNode(to_index)
        if to_node == 0:
            return 0
        if from_node == 0:  # 從出發點出發，不需要停留與緩衝
            return travel_minutes[0][to_node]
        visit = visits[from_node - 1]
        return visit.duration + buffer + travel_minutes[from_node][to_node]

    travel_index = routing.RegisterTransitCallback(travel_callback)
    routing.SetArcCostEvaluatorOfAllVehicles(travel_index)

    time_index = routing.RegisterTransitCallback(time_callback)
    routing.AddDimension(
        time_index,
        DAY_END_MINUTE,  # 允許在門口等待的上限（slack）：太早到可以等
        DAY_END_MINUTE,  # 時間軸上限
        False,  # 出發時間不是 0，由下面固定
        "Time",
    )
    time_dimension = routing.GetDimensionOrDie("Time")

    # 出發時間固定
    time_dimension.CumulVar(routing.Start(0)).SetRange(start_minute, start_minute)

    # 每間物件：開始看房的時間要落在房東可看時段內；排不進可以放棄，但要付懲罰
    for node, visit in enumerate(visits, start=1):
        index = manager.NodeToIndex(node)
        time_dimension.CumulVar(index).SetRange(visit.earliest, visit.latest)
        routing.AddDisjunction([index], DROP_PENALTY_BASE * visit.priority)

    params = pywrapcp.DefaultRoutingSearchParameters()
    params.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PATH_CHEAPEST_ARC
    params.local_search_metaheuristic = (
        routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
    )
    params.time_limit.FromMilliseconds(time_limit_ms)

    solution = routing.SolveWithParameters(params)
    if solution is None:  # 理論上有放棄機制就一定有解，這裡只是保險
        return ScheduleResult(feasible=False, conflicts=[v.listing_id for v in visits])

    order: list[str] = []
    arrival: dict[str, int] = {}
    total_travel = 0
    index = routing.Start(0)
    while not routing.IsEnd(index):
        node = manager.IndexToNode(index)
        if node != 0:
            visit = visits[node - 1]
            order.append(visit.listing_id)
            arrival[visit.listing_id] = solution.Min(time_dimension.CumulVar(index))
        next_index = solution.Value(routing.NextVar(index))
        if not routing.IsEnd(next_index):
            total_travel += travel_minutes[node][manager.IndexToNode(next_index)]
        index = next_index

    conflicts = [v.listing_id for v in visits if v.listing_id not in arrival]
    return ScheduleResult(
        feasible=not conflicts,
        order=order,
        arrival=arrival,
        conflicts=conflicts,
        total_travel_minutes=total_travel,
    )
