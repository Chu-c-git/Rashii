"""市場分析使用查詢工具的兩種方式：

- MCPMarketTools：透過 MCP 呼叫全組共用的 rashii-tools server（設定 MCP_URL 時使用）
- LocalMarketTools：在同一支程式內直接呼叫 app/tools/real_estate.py（單元測試、本機開發）
"""

import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Protocol

from app.config import get_settings
from app.data.repository import RentalRepository, get_rental_repository
from app.tools.real_estate import query_comparables as _local_query_comparables
from app.tools.real_estate import query_nearby_areas as _local_query_nearby_areas


class MarketTools(Protocol):
    def query_comparables(
        self,
        lat: float,
        lng: float,
        rings: int = 2,
        months: int = 12,
        room_type: str | None = None,
        exclude_ids: list[str] | None = None,
        max_age_diff: int | None = None,
        target_age_years: float | None = None,
        exclude_591_id: str | None = None,
    ) -> list[dict[str, Any]]: ...

    def query_nearby_areas(
        self,
        lat: float,
        lng: float,
        room_type: str | None = None,
        ring: int = 3,
        max_areas: int = 5,
    ) -> list[dict[str, Any]]: ...


class MarketToolError(RuntimeError):
    """MCP 市場分析工具回傳錯誤。"""


def _run_sync(coro):
    """在同步函式中執行 coroutine；若已有事件迴圈則於背景執行緒執行。"""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    with ThreadPoolExecutor(max_workers=1) as executor:
        return executor.submit(asyncio.run, coro).result()


def _structured(result: Any) -> Any:
    """取出 MCP 工具回傳的結構化內容。"""
    if getattr(result, "is_error", False) or getattr(result, "isError", False):
        texts = [getattr(c, "text", "") for c in getattr(result, "content", [])]
        raise MarketToolError("；".join(t for t in texts if t) or "MCP 工具執行失敗")
    data = getattr(result, "structured_content", None)
    if data is None:
        data = getattr(result, "structuredContent", None)
    if data is None:
        data = json.loads(result.content[0].text)
    if isinstance(data, dict) and set(data) == {"result"}:
        data = data["result"]
    return data


class LocalMarketTools:
    """本機直接呼叫 real_estate.py（沒有設定 SUPABASE 時安全回傳空列表）。"""

    def __init__(self, repo: RentalRepository | None = None):
        self._repo = repo

    def _get_repo(self) -> RentalRepository | None:
        return self._repo if self._repo is not None else get_rental_repository()

    def query_comparables(
        self,
        lat: float,
        lng: float,
        rings: int = 2,
        months: int = 12,
        room_type: str | None = None,
        exclude_ids: list[str] | None = None,
        max_age_diff: int | None = None,
        target_age_years: float | None = None,
        exclude_591_id: str | None = None,
    ) -> list[dict[str, Any]]:
        repo = self._get_repo()
        if repo is None:
            return []
        return _local_query_comparables(
            repo,
            lat=lat,
            lng=lng,
            rings=rings,
            months=months,
            room_type=room_type,
            exclude_ids=exclude_ids,
            max_age_diff=max_age_diff,
            target_age_years=target_age_years,
            exclude_591_id=exclude_591_id,
        )

    def query_nearby_areas(
        self,
        lat: float,
        lng: float,
        room_type: str | None = None,
        ring: int = 3,
        max_areas: int = 5,
    ) -> list[dict[str, Any]]:
        repo = self._get_repo()
        if repo is None:
            return []
        return _local_query_nearby_areas(
            repo,
            lat=lat,
            lng=lng,
            room_type=room_type,
            ring=ring,
            max_areas=max_areas,
        )


class MCPMarketTools:
    """透過 MCP 呼叫 rashii-tools。target 可為 Streamable HTTP URL 或 MCPServer 物件。"""

    def __init__(self, target: Any):
        self.target = target

    async def _call(self, name: str, arguments: dict[str, Any]) -> Any:
        from mcp import Client

        async with Client(self.target) as client:
            result = await client.call_tool(name, arguments)
        return _structured(result)

    def call(self, name: str, arguments: dict[str, Any]) -> Any:
        try:
            return _run_sync(self._call(name, arguments))
        except MarketToolError:
            raise
        except Exception as exc:
            raise MarketToolError(f"MCP 工具 {name} 呼叫失敗：{exc}") from exc

    def query_comparables(
        self,
        lat: float,
        lng: float,
        rings: int = 2,
        months: int = 12,
        room_type: str | None = None,
        exclude_ids: list[str] | None = None,
        max_age_diff: int | None = None,
        target_age_years: float | None = None,
        exclude_591_id: str | None = None,
    ) -> list[dict[str, Any]]:
        args: dict[str, Any] = {"lat": lat, "lng": lng, "rings": rings, "months": months}
        optional = {
            "room_type": room_type,
            "exclude_ids": exclude_ids,
            "max_age_diff": max_age_diff,
            "target_age_years": target_age_years,
            "exclude_591_id": exclude_591_id,
        }
        args.update({k: v for k, v in optional.items() if v is not None})
        return self.call("query_comparables", args)["comparables"]

    def query_nearby_areas(
        self,
        lat: float,
        lng: float,
        room_type: str | None = None,
        ring: int = 3,
        max_areas: int = 5,
    ) -> list[dict[str, Any]]:
        args: dict[str, Any] = {"lat": lat, "lng": lng, "ring": ring, "max_areas": max_areas}
        if room_type is not None:
            args["room_type"] = room_type
        return self.call("query_nearby_areas", args)["areas"]


def get_market_tools() -> MarketTools:
    url = get_settings().mcp_url
    return MCPMarketTools(url) if url else LocalMarketTools()
