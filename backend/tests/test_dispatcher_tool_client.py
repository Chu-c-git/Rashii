"""任務分派的 591 擷取 client：本機路徑、MCP 路徑與錯誤轉換。"""

import pytest

from app.agents.dispatcher import tool_client
from app.agents.dispatcher.tool_client import (
    LocalListingTools,
    MCPListingTools,
    get_listing_tools,
)
from app.agents.state import Listing
from app.config import Settings
from app.mcp_servers import server as mcp_server
from app.mcp_servers.server import mcp
from app.tools.listing_extractor import ListingFetchError, ParsedListing

URL = "https://rent.591.com.tw/22413225"
PARSED = ParsedListing(
    listing=Listing(source="591", source_id="R1", rent_ntd=20000, address="台北市內湖區"),
    photo_urls=["https://img.591.com.tw/a.jpg"],
    conflicts=["租金不一致"],
    mgmt_fee_monthly=2477,
)


def test_local_tools_call_extractor(monkeypatch):
    monkeypatch.setattr(tool_client, "fetch_591_listing", lambda url: PARSED)
    assert LocalListingTools().fetch_listing(URL) is PARSED


def test_get_listing_tools_follows_mcp_url(monkeypatch):
    monkeypatch.setattr(tool_client, "get_settings", lambda: Settings(mcp_url=""))
    assert isinstance(get_listing_tools(), LocalListingTools)
    monkeypatch.setattr(tool_client, "get_settings", lambda: Settings(mcp_url="http://x/mcp"))
    assert isinstance(get_listing_tools(), MCPListingTools)


def test_mcp_tools_roundtrip_in_memory(monkeypatch):
    monkeypatch.setattr(mcp_server, "_fetch_591_listing", lambda url: PARSED)
    parsed = MCPListingTools(mcp).fetch_listing(URL)
    assert parsed.listing.rent_ntd == 20000
    assert parsed.photo_urls == PARSED.photo_urls
    assert parsed.conflicts == ["租金不一致"]
    assert parsed.mgmt_fee_monthly == 2477


def test_mcp_tools_tolerate_server_without_mgmt_fee(monkeypatch):
    async def old_call(self, url):
        return {"listing": {"source": "591", "rent_ntd": 20000}}  # 舊版 server 沒有管理費欄位

    monkeypatch.setattr(MCPListingTools, "_call", old_call)
    assert MCPListingTools(mcp).fetch_listing(URL).mgmt_fee_monthly is None


def test_mcp_tool_error_becomes_listing_fetch_error(monkeypatch):
    def boom(url):
        raise ListingFetchError("物件已下架")

    monkeypatch.setattr(mcp_server, "_fetch_591_listing", boom)
    with pytest.raises(ListingFetchError, match="物件已下架"):
        MCPListingTools(mcp).fetch_listing(URL)


def test_transport_error_becomes_listing_fetch_error():
    # 連不上的位址：底層可能丟 ExceptionGroup，一律轉成 ListingFetchError
    with pytest.raises(ListingFetchError):
        MCPListingTools("http://127.0.0.1:9/mcp").fetch_listing(URL)
