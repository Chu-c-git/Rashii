"""行程管家 LangGraph 圖的端對端測試（會實際呼叫 OR-Tools，不呼叫 LLM）。

這裡用本機版的排程工具，專注測流程；透過 MCP 執行的情況見 test_mcp_server.py。
"""

import uuid

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from app.agents.scheduler.finance_channel import LocalFinanceReviewer
from app.agents.scheduler.graph import build_scheduler_graph
from app.agents.scheduler.tool_client import LocalSchedulingTools

START = [24.99, 121.54]
NEAR = [25.00, 121.55]
MID = [24.995, 121.548]
FAR = [25.03, 121.56]


class EmptyRepository:
    """沒有任何物件資料的資料庫：讓這些測試不連 Supabase、行為與沒有資料庫時相同。"""

    def get_listing(self, listing_id):
        return None

    def area_median_rent(self, lat, lng, room_type):
        return None


def start_run(inputs):
    graph = build_scheduler_graph(
        InMemorySaver(),
        tools=LocalSchedulingTools(),
        finance=LocalFinanceReviewer(),
        repo=EmptyRepository(),
    )
    config = {"configurable": {"thread_id": str(uuid.uuid4())}}
    return graph, config, graph.invoke(inputs, config)


def paused_value(result):
    """圖停下來（interrupt）時要給使用者看的內容。"""
    assert "__interrupt__" in result, "預期圖會停下來等使用者"
    return result["__interrupt__"][0].value


def test_mode_b_all_fit_then_finalize_with_calendar():
    graph, config, result = start_run(
        {
            "constraints": {
                "start_location": START,
                "available_from": "13:00",
                "available_until": "18:00",
                "date": "2026-11-14",
                "hourly_wage_ntd": 200,
            },
            "candidates": [
                {"listing_id": "A", "location": NEAR, "room_type": "套房", "appointment": "13:30"},
                {
                    "listing_id": "B",
                    "location": FAR,
                    "room_type": "整層住家",
                    "appointment": "15:00",
                },
            ],
        }
    )
    paused = paused_value(result)
    assert paused["type"] == "confirm"
    assert paused["recommendation"]["kind"] == "base"
    assert result["planning_mode"] == "B"
    assert result["landlord_drafts"] == []  # 都已約好，不需要傳訊息

    final = graph.invoke(Command(resume={"choice": "recommended"}), config)
    assert final["status"] == "done"
    assert [(i["listing_id"], i["start"], i["end"]) for i in final["itinerary"]] == [
        ("A", "13:30", "13:45"),
        ("B", "15:00", "15:30"),
    ]
    assert final["ics"].count("BEGIN:VEVENT") == 2
    assert "DTSTART:20261114T053000Z" in final["ics"]  # 台北 13:30 = UTC 05:30


def test_asks_user_when_location_is_missing_then_continues():
    graph, config, result = start_run(
        {
            "constraints": {"start_location": START},
            "candidates": [
                {"listing_id": "A", "title": "採光一房", "availability_text": "下午都可以"}
            ],
        }
    )
    paused = paused_value(result)
    assert paused["type"] == "need_info"
    assert any("採光一房" in q for q in paused["questions"])

    result = graph.invoke(Command(resume={"candidates": {"A": {"location": NEAR}}}), config)
    assert paused_value(result)["type"] == "confirm"


def test_mode_a_infers_missing_data_and_drafts_invitations():
    _, _, result = start_run(
        {
            "constraints": {"start_location": START},
            "candidates": [
                {
                    "listing_id": "A",
                    "title": "採光一房",
                    "location": NEAR,
                    "availability_text": "週六下午都可以",
                },
                {
                    "listing_id": "B",
                    "title": "木質暖宅",
                    "location": FAR,
                    "availability_text": "下午3點以後",
                },
            ],
        }
    )
    assert paused_value(result)["type"] == "confirm"
    assert result["planning_mode"] == "A"
    # 缺的資料自行推估並標記，而不是全部丟回去問使用者
    assert any("時薪" in a for a in result["assumptions"])
    assert any("解讀為 15:00–21:00" in a for a in result["assumptions"])
    drafts = {d["listing_id"]: d["text"] for d in result["landlord_drafts"]}
    assert set(drafts) == {"A", "B"}
    assert "想預約看房" in drafts["A"]


def test_negotiates_with_finance_and_keeps_the_cheapest_listing():
    # A、B 都約 14:00，當天只能看到 14:20、也不能改天：一定要放棄一間
    graph, config, result = start_run(
        {
            "constraints": {
                "start_location": START,
                "available_from": "13:30",
                "available_until": "14:20",
                "allow_split_days": False,
                "hourly_wage_ntd": 200,
            },
            "candidates": [
                {
                    "listing_id": "A",
                    "location": NEAR,
                    "room_type": "套房",
                    "appointment": "14:00",
                    "monthly_cost_ntd": 18250,  # 成本最低
                },
                {
                    "listing_id": "B",
                    "location": MID,
                    "room_type": "套房",
                    "appointment": "14:00",
                    "monthly_cost_ntd": 21180,
                },
            ],
        }
    )
    paused_value(result)
    finance_replies = [m for m in result["agent_messages"] if m["sender"] == "finance"]
    assert finance_replies, "應該要和財務精算 Agent 協商"
    if any(m["performative"] == "reject" for m in finance_replies):
        assert "A" in result["protected"]

    final = graph.invoke(Command(resume={"choice": "recommended"}), config)
    assert [i["listing_id"] for i in final["itinerary"]] == ["A"]  # 保住成本最低的 A


def test_replans_when_landlord_replies_with_new_time():
    graph, config, result = start_run(
        {
            "constraints": {
                "start_location": START,
                "available_from": "12:40",
                "available_until": "18:00",
                "hourly_wage_ntd": 200,
            },
            "candidates": [
                {"listing_id": "A", "location": NEAR, "appointment": "13:00"},
                {"listing_id": "B", "location": FAR, "appointment": "13:45"},
            ],
        }
    )
    first = paused_value(result)
    assert first["recommendation"]["kind"] != "base"  # 原本排不進
    assert first["alternatives"]

    result = graph.invoke(Command(resume={"updates": {"B": {"appointment": "14:30"}}}), config)
    assert paused_value(result)["recommendation"]["kind"] == "base"
    assert result["replan_count"] == 1


def test_user_can_cancel():
    graph, config, result = start_run(
        {
            "constraints": {"start_location": START},
            "candidates": [{"listing_id": "A", "location": NEAR, "appointment": "14:00"}],
        }
    )
    paused_value(result)
    final = graph.invoke(Command(resume={"cancel": True}), config)
    assert final["status"] == "cancelled"
    assert "itinerary" not in final


def test_invalid_input_stops_before_planning():
    _, _, result = start_run(
        {"constraints": {"available_from": "下午"}, "candidates": [{"listing_id": "A"}]}
    )
    assert result["status"] == "invalid_request"
    assert "__interrupt__" not in result
    assert any("available_from「下午」" in e for e in result["errors"])


def test_internal_listing_id_is_shown_as_address():
    _, _, result = start_run(
        {
            "constraints": {"start_location": START},
            "candidates": [
                {"listing_id": "this-listing", "address": "臺北市文山區萬壽路", "location": NEAR}
            ],
        }
    )
    paused = paused_value(result)
    # 只檢查使用者看得到的文字；listing_id 欄位本身是給程式對應用的，保留內部代號
    shown = [d["text"] for d in paused["landlord_drafts"]]
    shown += paused["assumptions"] + [step["detail"] for step in result["trace"]]
    assert not any("this-listing" in text for text in shown)
    assert "臺北市文山區萬壽路" in paused["landlord_drafts"][0]["text"]


STUDIO_START = [24.9867, 121.576]
DAY = {
    "start_location": STUDIO_START,
    "date": "2026-12-12",
    "available_from": "13:00",
    "available_until": "18:00",
    "hourly_wage_ntd": 196,
}


def test_mode_a_itinerary_uses_the_same_times_as_the_invitations():
    graph, config, result = start_run(
        {
            "constraints": DAY,
            "candidates": [
                {
                    "listing_id": "demo-wanshou",
                    "title": "萬壽路套房",
                    "location": [24.9893, 121.5747],
                    "room_type": "獨立套房",
                    "window": ["13:00", "16:00"],
                },
                {
                    "listing_id": "demo-jingmei",
                    "title": "景美站整層",
                    "location": [24.9928, 121.5409],
                    "room_type": "整層住家",
                    "window": ["15:00", "18:00"],
                },
            ],
        }
    )
    drafts = {d["listing_id"]: d["text"] for d in paused_value(result)["landlord_drafts"]}
    final = graph.invoke(Command(resume={"choice": "recommended"}), config)
    for stop in final["itinerary"]:
        assert int(stop["start"][-2:]) % 5 == 0  # 取整到 5 分鐘
        assert f"請問 {stop['start']} 方便嗎" in drafts[stop["listing_id"]]


def test_user_facing_text_uses_titles_not_ids():
    _, _, result = start_run(
        {
            "constraints": DAY,
            "candidates": [
                {
                    "listing_id": "demo-wanshou",
                    "title": "政大萬壽路獨立套房",
                    "location": [24.9893, 121.5747],
                    "appointment": "14:00",
                    "monthly_cost_ntd": 11200,
                },
                {
                    "listing_id": "demo-gongguan",
                    "title": "公館站獨立套房",
                    "location": [25.0147, 121.5343],
                    "appointment": "14:10",
                    "monthly_cost_ntd": 10200,
                },
                {
                    "listing_id": "demo-techbldg",
                    "title": "科技大樓站分租套房",
                    "location": [25.0262, 121.5436],
                    "appointment": "14:20",
                    "monthly_cost_ntd": 9800,
                },
            ],
        }
    )
    paused = paused_value(result)
    shown = [a["summary"] for a in paused["alternatives"]]
    shown += [m["reason"] for m in paused["agent_messages"]]
    shown += [step["detail"] for step in result["trace"]]
    assert paused["alternatives"]  # 確實排不進、有替代方案
    assert not any("demo-" in text for text in shown)
    split = [a for a in paused["alternatives"] if a["kind"] == "split_days"]
    plan_split = [a for a in result["plan"]["alternatives"] if a["kind"] == "split_days"]
    if plan_split and plan_split[0]["second_day"]["conflicts"]:
        assert "兩天都排不進" in split[0]["summary"]  # 改天也排不進的物件要講清楚
