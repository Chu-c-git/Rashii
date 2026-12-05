"""rashii-tools MCP server 的測試：用記憶體內連線（不開網路埠）呼叫 MCP tools。"""

import json
import uuid

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from mcp import Client

from app.agents.scheduler.finance_channel import LocalFinanceReviewer
from app.agents.scheduler.graph import build_scheduler_graph
from app.agents.scheduler.tool_client import (
    LocalSchedulingTools,
    MCPSchedulingTools,
    MCPToolError,
)
from app.data.repository import RepositoryError
from app.mcp_servers import server as mcp_server
from app.mcp_servers.server import mcp
from app.tools.route_solver import Visit
from tests.test_real_estate import FakeRepo
from tests.test_scheduler_graph import EmptyRepository

START = (24.99, 121.54)
NEAR = (25.00, 121.55)
FAR = (25.03, 121.56)


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.mark.anyio
async def test_server_lists_scheduling_tools():
    async with Client(mcp) as client:
        listed = await client.list_tools()
    names = {tool.name for tool in listed.tools}
    assert {"travel_matrix", "solve_route", "taxi_fare", "score_alternative"} <= names


@pytest.mark.anyio
async def test_taxi_fare_tool():
    async with Client(mcp) as client:
        result = await client.call_tool("taxi_fare", {"distance_km": 1.0, "night": True})
    assert "105" in result.content[0].text  # 起程 85 元 + 夜間 20 元


def test_mcp_tools_match_local_tools():
    """透過 MCP 呼叫與在本機直接呼叫，結果要完全一樣。"""
    visits = [Visit("A", 780, 785), Visit("B", 780, 785, priority=5)]
    local, remote = LocalSchedulingTools(), MCPSchedulingTools(mcp)

    matrix = remote.travel_matrix(START, [NEAR, FAR], "transit")
    assert matrix == local.travel_matrix(START, [NEAR, FAR], "transit")

    via_mcp = remote.solve_route(visits, matrix, 750, 10)
    assert via_mcp == local.solve_route(visits, matrix, 750, 10)
    assert via_mcp.conflicts == ["A"]  # 同時段只能看一間，剔除優先度低的 A


def test_invalid_arguments_come_back_as_tool_error():
    with pytest.raises(MCPToolError, match="矩陣"):
        # 交通時間矩陣大小不符：錯誤原因要傳回給 Agent，讓它自行修正參數
        MCPSchedulingTools(mcp).solve_route([Visit("A", 780, 790)], [[0]], 750, 10)


def test_scheduler_plans_through_mcp_and_negotiates():
    """行程管家透過 MCP 排程，並與財務精算協商：同時段只能看一間時，保住成本最低的 A。"""
    graph = build_scheduler_graph(
        InMemorySaver(),
        tools=MCPSchedulingTools(mcp),
        finance=LocalFinanceReviewer(),
        repo=EmptyRepository(),
    )
    config = {"configurable": {"thread_id": str(uuid.uuid4())}}
    near, mid = [25.00, 121.55], [24.995, 121.548]
    result = graph.invoke(
        {
            "constraints": {
                "start_location": list(START),
                "available_from": "13:30",
                "available_until": "14:20",
                "allow_split_days": False,
                "hourly_wage_ntd": 200,
            },
            "candidates": [
                {
                    "listing_id": "A",
                    "location": near,
                    "appointment": "14:00",
                    "monthly_cost_ntd": 18250,
                },
                {
                    "listing_id": "B",
                    "location": mid,
                    "appointment": "14:00",
                    "monthly_cost_ntd": 21180,
                },
            ],  # fmt: skip
        },
        config,
    )
    assert result["__interrupt__"][0].value["type"] == "confirm"
    assert any(m["sender"] == "finance" for m in result["agent_messages"])

    final = graph.invoke(Command(resume={"choice": "recommended"}), config)
    assert [i["listing_id"] for i in final["itinerary"]] == ["A"]


# ---------- 市場分析 MCP tools ----------


@pytest.mark.anyio
async def test_server_lists_market_tools():
    async with Client(mcp) as client:
        listed = await client.list_tools()
    names = {tool.name for tool in listed.tools}
    assert {"query_comparables", "query_nearby_areas"} <= names


@pytest.mark.anyio
async def test_market_mcp_tools_with_fake_repo(monkeypatch):
    fake_repo = FakeRepo(
        rows=[
            {
                "source": "lvr",
                "source_id": "L1",
                "distance_m": 120.0,
                "rent_twd_per_month": 15500.0,
                "event_date": "2026-06-01",
            }
        ],
        areas={
            "default": {
                "level": "village",
                "month": "2026-10-01",
                "n": 10,
                "median_rent_twd_per_month": 16000.0,
            }
        },
    )
    monkeypatch.setattr(mcp_server, "get_rental_repository", lambda: fake_repo)

    async with Client(mcp) as client:
        comp_res = await client.call_tool(
            "query_comparables", {"lat": 24.99, "lng": 121.55, "rings": 2}
        )
        area_res = await client.call_tool(
            "query_nearby_areas", {"lat": 24.99, "lng": 121.55, "room_type": "獨立套房"}
        )

    assert not comp_res.is_error
    comp_data = json.loads(comp_res.content[0].text)
    assert comp_data["comparables"][0]["id"] == "lvr:L1"
    assert comp_data["comparables"][0]["deal_date"] == "2026-06-01"

    assert not area_res.is_error
    area_data = json.loads(area_res.content[0].text)
    assert area_data["areas"][0]["median_all_in"] == 16000


@pytest.mark.anyio
async def test_market_mcp_tools_sanitize_errors(monkeypatch):
    # 1. 未設定資料庫連線時，不洩漏環境變數名稱
    monkeypatch.setattr(mcp_server, "get_rental_repository", lambda: None)
    async with Client(mcp) as client:
        missing_res = await client.call_tool("query_comparables", {"lat": 24.99, "lng": 121.55})
    assert missing_res.is_error
    msg = missing_res.content[0].text
    assert "資料庫服務未設定" in msg
    assert "SUPABASE_KEY" not in msg

    # 2. RepositoryError 時，不洩漏內部 URL 或 HTTP 細節
    class FailingRepo:
        def find_comparables(self, *args, **kwargs):
            raise RepositoryError("https://secret.supabase.co 401 secret-key-leak")

    monkeypatch.setattr(mcp_server, "get_rental_repository", lambda: FailingRepo())
    async with Client(mcp) as client:
        err_res = await client.call_tool("query_comparables", {"lat": 24.99, "lng": 121.55})
    assert err_res.is_error
    err_msg = err_res.content[0].text
    assert "資料庫查詢失敗" in err_msg
    assert "secret.supabase.co" not in err_msg


# ---------- 任務分派 MCP tool ----------


@pytest.mark.anyio
async def test_extract_591_listing_returns_photo_urls(monkeypatch):
    from app.agents.state import Listing
    from app.tools.listing_extractor import ParsedListing

    parsed = ParsedListing(
        listing=Listing(source="591", source_id="R1", rent_ntd=20000, address="台北市內湖區"),
        photo_urls=["https://img.591.com.tw/a.jpg"],
        conflicts=[],
    )
    monkeypatch.setattr(mcp_server, "_fetch_591_listing", lambda url: parsed)
    async with Client(mcp) as client:
        listed = await client.list_tools()
        result = await client.call_tool(
            "extract_591_listing", {"url": "https://rent.591.com.tw/22413225"}
        )
    assert "extract_591_listing" in {t.name for t in listed.tools}
    assert not result.is_error
    data = json.loads(result.content[0].text)
    assert data["listing"]["rent_ntd"] == 20000
    assert data["photo_urls"] == ["https://img.591.com.tw/a.jpg"]


@pytest.mark.anyio
async def test_extract_591_listing_maps_fetch_error_to_tool_error(monkeypatch):
    from app.tools.listing_extractor import ListingFetchError

    def boom(url):
        raise ListingFetchError("物件已下架")

    monkeypatch.setattr(mcp_server, "_fetch_591_listing", boom)
    async with Client(mcp) as client:
        result = await client.call_tool("extract_591_listing", {"url": "https://rent.591.com.tw/1"})
    assert result.is_error
    assert "物件已下架" in result.content[0].text
