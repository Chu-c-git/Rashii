"""任務分派擷取 591 刊登頁的兩種方式：

- MCPListingTools：透過 MCP 呼叫 rashii-tools 的 extract_591_listing（設定 MCP_URL 時使用）
- LocalListingTools：在同一支程式內直接呼叫 app/tools/listing_extractor.py

兩者都回傳 ParsedListing（不含照片內容），所有錯誤統一轉成 ListingFetchError，
呼叫端失敗時改請使用者上傳照片。照片由呼叫端用 download_photos 自行下載。
"""

import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Protocol

from app.agents.state import Listing
from app.config import get_settings
from app.tools.listing_extractor import ListingFetchError, ParsedListing, fetch_591_listing


class ListingTools(Protocol):
    def fetch_listing(self, url: str) -> ParsedListing: ...


def _run_sync(coro):
    """在同步函式中執行 coroutine；若已有事件迴圈則於背景執行緒執行。"""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    with ThreadPoolExecutor(max_workers=1) as executor:
        return executor.submit(asyncio.run, coro).result()


def _structured(result: Any) -> dict:
    """取出 MCP 工具回傳的結構化內容；工具回報錯誤時丟 ListingFetchError。"""
    if getattr(result, "is_error", False) or getattr(result, "isError", False):
        texts = [getattr(c, "text", "") for c in getattr(result, "content", [])]
        raise ListingFetchError("；".join(t for t in texts if t) or "MCP 工具執行失敗")
    data = getattr(result, "structured_content", None)
    if data is None:
        data = getattr(result, "structuredContent", None)
    if data is None:
        data = json.loads(result.content[0].text)
    return data


class LocalListingTools:
    """本機直接呼叫 listing_extractor（單元測試、本機開發）。"""

    def fetch_listing(self, url: str) -> ParsedListing:
        return fetch_591_listing(url)


class MCPListingTools:
    """透過 MCP 呼叫 rashii-tools。target 可為 Streamable HTTP URL 或 MCPServer 物件。"""

    def __init__(self, target: Any):
        self.target = target

    async def _call(self, url: str) -> dict:
        from mcp import Client

        async with Client(self.target) as client:
            result = await client.call_tool("extract_591_listing", {"url": url})
        return _structured(result)

    def fetch_listing(self, url: str) -> ParsedListing:
        try:
            data = _run_sync(self._call(url))
            return ParsedListing(
                listing=Listing(**data["listing"]),
                photo_urls=list(data.get("photo_urls", [])),
                conflicts=list(data.get("conflicts", [])),
                mgmt_fee_monthly=data.get("mgmt_fee_monthly"),  # 舊版 server 沒有此欄位
            )
        except ListingFetchError:
            raise
        except Exception as exc:  # 連線失敗、ExceptionGroup、格式不符等一律轉成 ListingFetchError
            raise ListingFetchError(f"呼叫 MCP 擷取工具失敗：{exc}") from exc


def get_listing_tools() -> ListingTools:
    url = get_settings().mcp_url
    return MCPListingTools(url) if url else LocalListingTools()
