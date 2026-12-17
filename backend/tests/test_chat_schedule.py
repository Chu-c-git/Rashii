"""聊天外殼圖的多筆網址排行程：分流、591 抓取只做一次、interrupt 往返、回覆與狀態清理。
不連網路：591 抓取、地圖、資料庫都用替身，排程用本機版工具。"""

import threading
import uuid
from datetime import date, timedelta

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command

from app.agents.chat.graph import (
    MAX_SCHEDULE_LISTINGS,
    build_chat_graph,
    chat_input,
    make_schedule_node,
    make_schedule_prepare_node,
    route_after_input,
    schedule_links,
    schedule_reply,
)
from app.agents.scheduler.finance_channel import LocalFinanceReviewer
from app.agents.scheduler.graph import build_scheduler_graph
from app.agents.scheduler.tool_client import LocalSchedulingTools
from app.agents.state import Listing, SupervisorState
from app.tools.listing_extractor import ListingFetchError, ParsedListing

FUTURE_DAY = (date.today() + timedelta(days=30)).isoformat()  # 不寫死日期，避免過期
URLS = [
    "https://rent.591.com.tw/11111111",
    "https://www.591.com.tw/rent-detail-22222222.html",
    "https://m.591.com.tw/mobile-detail-2-33333333.html",
]
PLACES = {
    "政大": (24.9873, 121.5763),
    "A路1號": (24.9900, 121.5700),
    "B路2號": (24.9950, 121.5650),
    "C路3號": (24.9920, 121.5600),
}


def parsed(listing_id: str, address: str | None, rent: int | None = 12000) -> ParsedListing:
    listing = Listing(
        source="591",
        source_id=listing_id,
        address=address,
        rent_ntd=rent,
        room_type="獨立套房",
    )
    return ParsedListing(listing=listing, photo_urls=[], conflicts=[])


class FakeListingTools:
    """記下每次抓取；results 的值是 ParsedListing 或要丟出的例外。"""

    def __init__(self, results: dict):
        self.results = results
        self.calls: list[str] = []
        self.lock = threading.Lock()

    def fetch_listing(self, url: str):
        with self.lock:
            self.calls.append(url)
        result = next(v for k, v in self.results.items() if k in url)
        if isinstance(result, Exception):
            raise result
        return result


class EmptyRepository:
    def get_listing(self, listing_id):
        return None

    def area_median_rent(self, lat, lng, room_type):
        return None


class FakeMaps:
    def geocode(self, address):
        return PLACES.get(address)


class RecordingLLM:
    """追問用替身：沒有 with_structured_output，所以誤走 chat_extract 會直接失敗。"""

    def __init__(self):
        self.prompt: list = []

    def invoke(self, prompt):
        self.prompt = prompt
        return AIMessage("第一間 13:00 到。")


def idle_supervisor():
    """不應被走到的總控子圖：走到就代表分流錯了。"""

    def boom(state: SupervisorState) -> dict:
        raise AssertionError("排行程不該進總控主圖")

    builder = StateGraph(SupervisorState)
    builder.add_node("dispatcher", boom)
    builder.add_edge(START, "dispatcher")
    builder.add_edge("dispatcher", END)
    return builder.compile()


def make_chat(results=None, llm=None):
    tools = FakeListingTools(
        results
        if results is not None
        else {
            "11111111": parsed("11111111", "A路1號"),
            "22222222": parsed("22222222", "B路2號", 15000),
            "33333333": ListingFetchError("已下架"),
        }
    )
    scheduler = build_scheduler_graph(
        tools=LocalSchedulingTools(),
        finance=LocalFinanceReviewer(),
        repo=EmptyRepository(),
        maps=FakeMaps(),
    )
    graph = build_chat_graph(
        MemorySaver(),
        supervisor=idle_supervisor(),
        llm=llm,
        scheduler=scheduler,
        listing_tools=tools,
    )
    return graph, tools, {"configurable": {"thread_id": str(uuid.uuid4())}}


def human(text: str) -> dict:
    return {"messages": [HumanMessage(text)]}


# ---------- 分流 ----------


def test_single_url_keeps_analysis_flow():
    update = chat_input(human("看這間 https://rent.591.com.tw/22408110"))
    assert update["chat_mode"] == "analyze"
    assert update["listing_url"] == "https://rent.591.com.tw/22408110"
    assert route_after_input(update) == "rashii"


def test_same_listing_twice_or_on_different_hosts_counts_once():
    text = "https://rent.591.com.tw/22408110 還有 https://www.591.com.tw/rent-detail-22408110.html"
    assert len(schedule_links(text)) == 1
    update = chat_input(human(text))
    assert update["chat_mode"] == "analyze"
    assert update["listing_url"] == "https://rent.591.com.tw/22408110"


def test_three_urls_on_different_hosts_go_to_schedule():
    update = chat_input(human(" ".join(URLS)))
    assert update["chat_mode"] == "schedule"
    assert update["schedule_ignored_urls"] == []
    assert "listing_url" not in update
    assert update["report"] is None and update["schedule_result"] is None  # 重置上一輪輸出
    assert route_after_input(update) == "schedule_prepare"
    assert [x["id"] for x in schedule_links(" ".join(URLS))] == ["11111111", "22222222", "33333333"]


def test_urls_over_the_cap_are_ignored_and_reported():
    urls = [f"https://rent.591.com.tw/{10000000 + i}" for i in range(MAX_SCHEDULE_LISTINGS + 2)]
    update = chat_input(human(" ".join(urls)))
    assert update["schedule_ignored_urls"] == urls[MAX_SCHEDULE_LISTINGS:]
    request = make_schedule_prepare_node(FakeListingTools({"": ListingFetchError("x")}))(
        human(" ".join(urls))
    )["schedule_request"]
    assert len(request["candidates"]) == MAX_SCHEDULE_LISTINGS
    reply = schedule_reply({**update, "schedule_result": {"status": "cancelled"}})
    assert urls[-1] in reply["messages"][0].content


def test_followup_after_schedule_goes_straight_to_followup():
    state = {**human("第一間幾點？"), "schedule_result": {"status": "done"}, "report": None}
    update = chat_input(state)
    assert update["chat_mode"] == "followup"
    assert route_after_input({**state, **update}) == "chat_followup"


def test_followup_with_report_still_goes_to_extract():
    state = {**human("為什麼？"), "report": {"verdict": {}}, "schedule_result": {"status": "done"}}
    update = chat_input(state)
    assert route_after_input({**state, **update}) == "chat_extract"


# ---------- 狀態清理 ----------


def test_single_url_after_schedule_turn_clears_schedule_request():
    state = {
        **human("改看這間 https://rent.591.com.tw/44444444"),
        "chat_mode": "schedule",
        "chat_schedule_turn": True,
        "schedule_request": {"candidates": [{"listing_id": "1"}], "constraints": {}},
        "schedule_result": {"status": "done"},
    }
    update = chat_input(state)
    assert update["chat_mode"] == "analyze"
    assert update["schedule_request"] is None and update["schedule_result"] is None


def test_photo_turn_after_followup_still_clears_schedule_request():
    state = {
        **human("看照片"),
        "chat_mode": "followup",  # 中間夾了一次行程追問
        "chat_schedule_turn": True,
        "chat_new_photos": True,
        "schedule_request": {"candidates": [{"listing_id": "1"}]},
        "schedule_result": {"status": "done"},
    }
    assert chat_input(state)["schedule_request"] is None


def test_external_schedule_request_is_preserved_on_analysis_turn():
    state = {
        **human("看這間 https://rent.591.com.tw/44444444"),
        "schedule_request": {"candidates": [{"listing_id": "X"}], "constraints": {}},
    }
    assert "schedule_request" not in chat_input(state)


def test_schedule_turn_does_not_touch_listing_url_so_next_url_is_compared_to_last_estimate():
    first = chat_input(human("https://rent.591.com.tw/44444444"))
    state = {**human("https://rent.591.com.tw/55555555"), "listing_url": first["listing_url"]}
    state["asking_rent_ntd"] = 9000  # 上一間的開價
    assert chat_input(state)["asking_rent_ntd"] is None
    schedule = chat_input({**human(" ".join(URLS)), "listing_url": first["listing_url"]})
    assert "listing_url" not in schedule


# ---------- 準備節點 ----------


def test_prepare_survives_partial_failures_and_builds_request():
    tools = FakeListingTools(
        {
            "11111111": parsed("11111111", "A路1號"),
            "22222222": NotImplementedError(),
            "33333333": ListingFetchError("已下架"),
        }
    )
    text = "幫我排 " + " ".join(URLS) + " 下週六下午"
    request = make_schedule_prepare_node(tools)(human(text))["schedule_request"]
    first, second, third = request["candidates"]
    assert first == {
        "listing_id": "11111111",
        "title": "A路1號",
        "address": "A路1號",
        "asking_rent_ntd": 12000,
        "room_type": "獨立套房",
    }
    assert second == {"listing_id": "22222222", "title": "591 物件 22222222"}
    assert third == {"listing_id": "33333333", "title": "591 物件 33333333"}
    assert request["constraints"] == {}
    assert "http" not in request["request_text"] and "下週六下午" in request["request_text"]
    assert len(tools.calls) == 3


def test_prepare_omits_empty_request_text_and_distinguishes_same_address():
    tools = FakeListingTools(
        {"11111111": parsed("11111111", "A路1號"), "22222222": parsed("22222222", "A路1號")}
    )
    request = make_schedule_prepare_node(tools)(human(f"{URLS[0]}、{URLS[1]}"))["schedule_request"]
    assert "request_text" not in request
    titles = [c["title"] for c in request["candidates"]]
    assert titles == ["A路1號（591 物件 11111111）", "A路1號（591 物件 22222222）"]


def test_scheduler_node_reports_invalid_request():
    node = make_schedule_node(subgraph=None)
    state = {"schedule_request": {"candidates": [{"listing_id": "1", "asking_rent_ntd": -5}]}}
    result = node(state, {})["schedule_result"]
    assert result["status"] == "invalid_request" and result["errors"]


# ---------- 整條流程 ----------


def run_to_confirm():
    graph, tools, config = make_chat()
    first = graph.invoke(human(" ".join(URLS)), config)
    need = first["__interrupt__"][0].value
    second = graph.invoke(
        Command(
            resume={
                "constraints": {
                    "start_address": "政大",
                    "date": FUTURE_DAY,
                    "available_from": "13:00",
                    "available_until": "18:00",
                },
                "candidates": {"33333333": {"address": "C路3號"}},
            }
        ),
        config,
    )
    return graph, tools, config, need, second


def test_full_run_need_info_then_confirm_then_done_with_coordinates():
    graph, tools, config, need, second = run_to_confirm()
    assert need["type"] == "need_info"
    assert need["missing"] == [
        {
            "scope": "constraints",
            "field": "start_address",
            "question": "請提供出發地點（地址或座標）。",
        },
        {
            "scope": "candidate",
            "listing_id": "33333333",
            "title": "591 物件 33333333",
            "field": "address",
            "question": "請提供「591 物件 33333333」的地址或座標。",
        },
    ]
    assert [m["question"] for m in need["missing"]] == need["questions"]

    confirm = second["__interrupt__"][0].value
    assert confirm["type"] == "confirm"
    assert confirm["start"] == {"address": "政大", "location": list(PLACES["政大"])}
    assert confirm["date"] == FUTURE_DAY and confirm["mode"] == "transit"
    route = confirm["route"]
    assert [r["listing_id"] for r in route] and set(route[0]) == {
        "day",
        "listing_id",
        "title",
        "address",
        "lat",
        "lng",
        "start",
        "end",
    }

    done = graph.invoke(Command(resume={"choice": "recommended"}), config)
    result = done["schedule_result"]
    assert result["status"] == "done"
    assert result["date"] == FUTURE_DAY and result["mode"] == "transit"
    assert result["start"] == {"address": "政大", "location": list(PLACES["政大"])}
    assert len(result["itinerary"]) == 3
    stop = next(i for i in result["itinerary"] if i["listing_id"] == "11111111")
    assert stop["address"] == "A路1號" and (stop["lat"], stop["lng"]) == PLACES["A路1號"]
    text = done["messages"][-1].content
    assert FUTURE_DAY in text and "出發地：政大" in text
    assert "1. 13:" in text and "2. " in text and "3. " in text
    assert len(tools.calls) == 3  # 兩次 interrupt／resume 之後 591 仍只抓了一次


def test_followup_after_full_run_uses_data_without_refetch_or_extract():
    llm = RecordingLLM()
    graph, tools, config = make_chat(llm=llm)
    graph.invoke(human(" ".join(URLS)), config)
    graph.invoke(
        Command(
            resume={
                "constraints": {"start_address": "政大"},
                "candidates": {"33333333": {"address": "C路3號"}},
            }
        ),
        config,
    )
    graph.invoke(Command(resume={"choice": "recommended"}), config)
    out = graph.invoke(human("第一間幾點？"), config)
    assert out["messages"][-1].content == "第一間 13:00 到。"
    assert "schedule_result" in llm.prompt[0].content
    assert len(tools.calls) == 3


def test_cancel_at_confirm():
    graph, _, config, _, _ = run_to_confirm()
    out = graph.invoke(Command(resume={"cancel": True}), config)
    assert out["schedule_result"]["status"] == "cancelled"
    assert "取消" in out["messages"][-1].content


def test_bad_form_answer_asks_again_instead_of_failing():
    graph, tools, config = make_chat()
    graph.invoke(human(" ".join(URLS)), config)
    bad = graph.invoke(
        Command(
            resume={
                "constraints": {"start_address": "政大", "available_from": "下午"},
                "candidates": {"33333333": {"address": "C路3號", "window": ["25:00", "x"]}},
            }
        ),
        config,
    )
    again = bad["__interrupt__"][0].value
    assert again["type"] == "need_info" and "格式不對" in again["notice"]
    assert len(again["missing"]) == 2  # 同樣的問題再問一次
    worse = graph.invoke(Command(resume="not a form"), config)
    assert "notice" in worse["__interrupt__"][0].value
    good = graph.invoke(
        Command(
            resume={
                "constraints": {
                    "start_address": "政大",
                    "available_from": "13:00",
                    "available_until": "18:00",
                },
                "candidates": {"33333333": {"address": "C路3號", "window": ["14:00", "16:00"]}},
            }
        ),
        config,
    )
    assert good["__interrupt__"][0].value["type"] == "confirm"
    assert len(tools.calls) == 3


# ---------- 回覆文字 ----------


def test_reply_two_days_left_out_and_landlord_check():
    state = {
        "schedule_request": {
            "candidates": [
                {"listing_id": "1", "title": "甲"},
                {"listing_id": "2", "title": "乙"},
                {"listing_id": "3", "title": "丙"},
            ]
        },
        "schedule_result": {
            "status": "done",
            "date": None,
            "start": {"address": None, "location": [25.0, 121.5]},
            "assumptions": [
                "「甲」還沒有房東的可看時段，先用你的可用時間排，需向房東確認。",
                "其他",
            ],
            "itinerary": [
                {"day": 1, "listing_id": "1", "title": "甲", "start": "13:00", "end": "13:20"},
                {"day": 2, "listing_id": "2", "title": "乙", "start": "10:00", "end": "10:20"},
            ],
        },
    }
    text = schedule_reply(state)["messages"][0].content
    assert "尚未指定日期" in text and "### 第 1 天" in text and "### 第 2 天" in text
    assert "1. 13:00–13:20 甲" in text and "1. 10:00–10:20 乙" in text
    assert "丙" in text and "請向房東確認" in text and "其他" not in text


def test_reply_for_failure_statuses():
    def reply(result):
        return schedule_reply({"schedule_result": result})["messages"][0].content

    assert "格式" in reply({"status": "invalid_request", "errors": ["日期錯"]})
    assert "日期錯" in reply({"status": "invalid_request", "errors": ["日期錯"]})
    assert "取消" in reply({"status": "cancelled"})
    assert "3 次" in reply({"status": "gave_up"})


def test_schedule_turn_drops_previous_listing_inputs():
    """回歸：照片估價 → 排行程 → 貼單筆網址，舊物件的地址與開價不可套到新物件。"""
    state = {
        "messages": [
            HumanMessage("https://rent.591.com.tw/11111111 https://rent.591.com.tw/22222222")
        ],
        "report": {"verdict": {}},
        "address": "臺北市文山區指南路二段64號",
        "asking_rent_ntd": 15000,
        "photos": ["data:image/jpeg;base64,x"],
        "user_profile": {"mgmt_fee_monthly": 500, "commute_address": "政大"},
    }
    update = chat_input(state)
    assert update["chat_mode"] == "schedule"
    assert update["address"] is None
    assert update["asking_rent_ntd"] is None
    assert update["photos"] == []
    assert update["user_profile"] == {"commute_address": "政大"}
