"""rashii-tools：全組共用的 MCP server，所有 Agent 透過它使用計算工具。

只開一個 server，避免每個 Agent 各起一個服務。工具邏輯一律寫在 app/tools/（附單元測試），
這裡只負責註冊與格式轉換；新增工具時在下方對應的區塊加上 @mcp.tool() 即可。

啟動（Streamable HTTP，預設 http://0.0.0.0:8100/mcp）：
    python -m app.mcp_servers.server
"""

from dataclasses import asdict
from typing import Literal

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from app.tools.fares import taxi_fare as _taxi_fare
from app.tools.maps import travel_matrix as _travel_matrix
from app.tools.route_solver import Visit, solve_viewing_route
from app.tools.schedule_cost import score_alternative as _score_alternative

HOST = "0.0.0.0"
PORT = 8100

mcp = MCPServer("rashii-tools")


# ---------- 5. 行程管家 ----------


@mcp.tool()
def travel_matrix(
    start: list[float],
    stops: list[list[float]],
    mode: Literal["transit", "driving", "walking", "bicycling"] = "transit",
    departure_time: str | None = None,
) -> dict:
    """交通時間矩陣（分鐘）。有設定 Google Maps 金鑰時用 Routes API，否則為估算值。

    start：出發地 [緯度, 經度]；stops：各物件 [緯度, 經度]。
    departure_time：出發時間（RFC 3339，例如 "2026-11-28T13:00:00+08:00"），大眾運輸會依班次計算。
    回傳 {"minutes": 方陣}，節點 0 是出發地，1..n 依序是各物件。
    """
    points = [tuple(p) for p in stops]
    return {"minutes": _travel_matrix(tuple(start), points, mode, departure_time)}


@mcp.tool()
def solve_route(
    visits: list[dict],
    travel_minutes: list[list[int]],
    start_minute: int,
    buffer: int = 10,
    time_limit_ms: int = 1000,
) -> dict:
    """排出帶時間窗的一日看房路線（VRPTW）。

    visits：[{listing_id, earliest, latest, duration, priority}]，時間皆為當天第幾分鐘。
    travel_minutes：交通時間方陣（分鐘），節點 0 是出發地。
    start_minute：出發時間（當天第幾分鐘）；buffer：每間之間的緩衝分鐘數。
    排不進的物件會依優先度剔除，列在 conflicts。
    """
    try:
        result = solve_viewing_route(
            [Visit(**v) for v in visits], travel_minutes, start_minute, buffer, time_limit_ms
        )
    except (ValueError, TypeError) as exc:
        # 參數錯誤以 ToolError 回報，錯誤原因會傳回給 Agent，讓它修正參數後重試
        raise ToolError(str(exc)) from exc
    return asdict(result)


@mcp.tool()
def taxi_fare(distance_km: float, night: bool = False) -> dict:
    """台北市計程車單趟車資（元）。distance_km：行駛距離（公里）；night：是否為夜間 23:00–06:00。"""
    try:
        return {"fare_ntd": _taxi_fare(distance_km, night)}
    except ValueError as exc:
        raise ToolError(str(exc)) from exc


@mcp.tool()
def score_alternative(
    extra_money_ntd: float,
    extra_minutes: float,
    hourly_wage_ntd: float,
    dropped_value_ntd: float = 0,
    reschedule_ntd: float = 0,
) -> dict:
    """替代方案的總代價（元）＝額外花費＋時間成本（時薪 50%）＋放棄物件的損失＋改約成本。"""
    try:
        cost = _score_alternative(
            extra_money_ntd, extra_minutes, hourly_wage_ntd, dropped_value_ntd, reschedule_ntd
        )
    except ValueError as exc:
        raise ToolError(str(exc)) from exc
    return asdict(cost)


# ---------- 其他 Agent 的工具請加在這裡 ----------


def main() -> None:
    mcp.run(transport="streamable-http", host=HOST, port=PORT)


if __name__ == "__main__":
    main()
