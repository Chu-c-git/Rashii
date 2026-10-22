"""Route_Solver：OR-Tools 帶時間窗的路徑排程（VRPTW，單車）。"""

from dataclasses import dataclass, field


@dataclass
class Visit:
    listing_id: str
    earliest: int  # 房東可看時段起點，當天第幾分鐘（例：14:00 → 840）
    latest: int  # 最晚抵達時間（分鐘）
    duration: int = 20  # 看房停留分鐘數


@dataclass
class ScheduleResult:
    feasible: bool
    order: list[str] = field(default_factory=list)
    arrival: dict[str, int] = field(default_factory=dict)
    conflicts: list[str] = field(default_factory=list)


def solve_viewing_route(
    visits: list[Visit],
    travel_minutes: list[list[int]],
    start_minute: int,
    buffer: int = 10,
) -> ScheduleResult:
    """travel_minutes[i][j]：節點 i → j 的交通分鐘數，節點 0 是出發點，1..n 對應 visits。

    TODO(練習 8)，步驟提示（參考 https://developers.google.com/optimization/routing/vrptw）：
      1. manager = pywrapcp.RoutingIndexManager(len(travel_minutes), 1, 0)
      2. routing = pywrapcp.RoutingModel(manager)
      3. transit callback = 交通時間 + 前一站停留時間 + buffer，RegisterTransitCallback
      4. routing.AddDimension(callback, 等待上限, 一天上限, False, "Time")
      5. 對每個 visit：time_dim.CumulVar(index).SetRange(earliest, latest)
      6. 出發點：CumulVar(routing.Start(0)).SetRange(start_minute, start_minute)
      7. SolveWithParameters → 讀出順序與每站抵達時間
      8. 無解時（進階）：逐一移除某個 visit 重解，找出是哪個時段造成衝突
    """
    raise NotImplementedError("TODO(練習 8)")
