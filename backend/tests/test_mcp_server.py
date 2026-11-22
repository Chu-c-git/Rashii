"""rashii-tools MCP server 的測試：用記憶體內連線（不開網路埠）呼叫 MCP tools。"""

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
from app.mcp_servers.server import mcp
from app.tools.route_solver import Visit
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
