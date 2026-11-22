"""行程管家使用排程工具的兩種方式：

- MCPSchedulingTools：透過 MCP 呼叫全組共用的 rashii-tools server（正式執行時使用）
- LocalSchedulingTools：在同一支程式內直接呼叫函式（單元測試、本機開發）

兩者介面相同，alternatives.py 不需要知道工具在哪裡執行。
設定 MCP_URL 時使用 MCP，留空則用本機版。
"""

import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Protocol

from app.config import get_settings
from app.tools.maps import LatLng, TravelMode, travel_matrix
from app.tools.route_solver import ScheduleResult, Visit, solve_viewing_route


class SchedulingTools(Protocol):
    def travel_matrix(
        self,
        start: LatLng,
        stops: list[LatLng],
        mode: TravelMode,
        departure_time: str | None = None,
    ) -> list[list[int]]:
        """交通時間方陣（分鐘），節點 0 是出發地。departure_time：出發時間（RFC 3339）。"""

    def solve_route(
        self, visits: list[Visit], travel_minutes: list[list[int]], start_minute: int, buffer: int
    ) -> ScheduleResult:
        """帶時間窗的看房路線排程。"""


class LocalSchedulingTools:
    def travel_matrix(self, start, stops, mode, departure_time=None):
        return travel_matrix(start, stops, mode, departure_time)

    def solve_route(self, visits, travel_minutes, start_minute, buffer):
        return solve_viewing_route(visits, travel_minutes, start_minute, buffer)


class MCPToolError(RuntimeError):
    """MCP 工具回傳錯誤（例如參數驗證失敗）。"""


def run_sync(coro):
    """在同步程式中執行 coroutine。

    已經有事件迴圈在跑時（例如在 Agent Server 內），改在新執行緒執行。
    """
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    with ThreadPoolExecutor(max_workers=1) as executor:
        return executor.submit(asyncio.run, coro).result()


def _structured(result: Any) -> Any:
    """取出 MCP 工具結果的結構化內容（相容 SDK 欄位命名與 {"result": ...} 包裝）。"""
    if getattr(result, "is_error", False) or getattr(result, "isError", False):
        texts = [getattr(c, "text", "") for c in getattr(result, "content", [])]
        raise MCPToolError("；".join(t for t in texts if t) or "MCP 工具執行失敗")
    data = getattr(result, "structured_content", None)
    if data is None:
        data = getattr(result, "structuredContent", None)
    if data is None:  # 沒有結構化內容時，退回解析文字內容
        data = json.loads(result.content[0].text)
    if isinstance(data, dict) and set(data) == {"result"}:
        data = data["result"]
    return data


class MCPSchedulingTools:
    """透過 MCP 呼叫 rashii-tools。target 可以是 URL（Streamable HTTP），
    也可以是 MCPServer 物件本身（記憶體內連線，測試用）。"""

    def __init__(self, target: Any):
        self.target = target

    async def _call(self, name: str, arguments: dict) -> Any:
        from mcp import Client

        async with Client(self.target) as client:
            result = await client.call_tool(name, arguments)
        return _structured(result)

    def call(self, name: str, arguments: dict) -> Any:
        return run_sync(self._call(name, arguments))

    def travel_matrix(self, start, stops, mode, departure_time=None):
        arguments = {"start": list(start), "stops": [list(s) for s in stops], "mode": mode}
        if departure_time:
            arguments["departure_time"] = departure_time
        data = self.call("travel_matrix", arguments)
        return data["minutes"]

    def solve_route(self, visits, travel_minutes, start_minute, buffer):
        data = self.call(
            "solve_route",
            {
                "visits": [
                    {
                        "listing_id": v.listing_id,
                        "earliest": v.earliest,
                        "latest": v.latest,
                        "duration": v.duration,
                        "priority": v.priority,
                    }
                    for v in visits
                ],
                "travel_minutes": travel_minutes,
                "start_minute": start_minute,
                "buffer": buffer,
            },
        )
        return ScheduleResult(**data)


def get_scheduling_tools() -> SchedulingTools:
    url = get_settings().mcp_url
    return MCPSchedulingTools(url) if url else LocalSchedulingTools()
