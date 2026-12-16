import json

import pytest
from langchain_core.messages import HumanMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from app.agents.dev_graphs import single_node_graph
from app.agents.dispatcher.node import dispatcher_node, plan_tasks, read_a2a_input
from app.agents.state import Listing, SupervisorState
from app.tools.listing_extractor import ListingFetchError, ParsedListing, parse_591_id

PHOTO = "data:image/jpeg;base64,AAAA"
ADDRESS = "台北市文山區"


def test_plan_tasks():
    assert plan_tasks(True, False) == ["estimate", "finance"]
    assert plan_tasks(True, True) == ["estimate", "finance", "scheduler"]
    assert plan_tasks(False, False) == ["finance"]


def test_parse_591_id():
    assert parse_591_id("https://rent.591.com.tw/22408110") == "22408110"
    assert parse_591_id("https://example.com/1") is None


def test_photo_entry_builds_user_listing():
    result = dispatcher_node(
        {"photos": [PHOTO], "address": "台北市文山區", "asking_rent_ntd": 19000}
    )
    assert result["listing"].source == "user"
    assert result["listing"].rent_ntd == 19000
    assert result["location"] is None  # 測試環境沒有地圖金鑰
    assert result["task_plan"] == ["estimate", "finance"]


def test_a2a_json_message_is_read():
    text = json.dumps({"photos": [PHOTO], "schedule_request": {"constraints": {}}})
    inputs = read_a2a_input({"messages": [HumanMessage(content=text)]})
    assert inputs["photos"] == [PHOTO]
    assert "schedule_request" in inputs


def test_591_url_interrupts_then_resumes_with_photos(monkeypatch):
    class FailingTools:
        def fetch_listing(self, url):
            raise ListingFetchError("模擬連線失敗")

    monkeypatch.setattr("app.agents.dispatcher.node.get_listing_tools", lambda: FailingTools())
    g = single_node_graph("dispatcher", dispatcher_node, SupervisorState).builder.compile(
        checkpointer=InMemorySaver()
    )
    config = {"configurable": {"thread_id": "t1"}}
    first = g.invoke({"listing_url": "https://rent.591.com.tw/22408110"}, config)
    assert "591" in first["__interrupt__"][0].value["reason"]

    result = g.invoke(
        Command(resume={"photos": [PHOTO], "address": ADDRESS, "asking_rent_ntd": 19000}),
        config,
    )
    assert result["photos"] == [PHOTO]
    assert result["listing"].rent_ntd == 19000
    assert "estimate" in result["task_plan"]


class FakeListingTools:
    def __init__(self, photo_urls):
        self.parsed = ParsedListing(
            listing=Listing(source="591", source_id="R1", rent_ntd=20000, address="台北市內湖區"),
            photo_urls=photo_urls,
            conflicts=["租金不一致"],
        )

    def fetch_listing(self, url):
        return self.parsed


def test_591_injected_client_downloads_photos_and_skips_failures(monkeypatch):
    def fake_download(urls):
        assert urls == ["https://img/1.jpg", "https://img/2.jpg"]
        return [PHOTO]  # 模擬第二張下載失敗被略過

    monkeypatch.setattr("app.agents.dispatcher.node.download_photos", fake_download)
    tools = FakeListingTools(["https://img/1.jpg", "https://img/2.jpg"])
    result = dispatcher_node(
        {"listing_url": "https://rent.591.com.tw/22413225"}, listing_tools=tools
    )
    assert result["photos"] == [PHOTO]
    assert result["listing"].rent_ntd == 20000
    assert result["data_conflicts"] == ["租金不一致"]
    assert "estimate" in result["task_plan"]


def _fee_tools(fee):
    tools = FakeListingTools([])
    tools.parsed.mgmt_fee_monthly = fee
    return tools


def test_591_mgmt_fee_goes_into_user_profile_without_mutating_state():
    profile = {"commute_address": "台北車站"}
    state = {"listing_url": "https://rent.591.com.tw/22413225", "photos": [PHOTO]}
    state["user_profile"] = profile
    result = dispatcher_node(state, listing_tools=_fee_tools(2477))
    assert result["user_profile"] == {"commute_address": "台北車站", "mgmt_fee_monthly": 2477}
    assert profile == {"commute_address": "台北車站"}


def test_591_zero_mgmt_fee_is_written():
    state = {"listing_url": "https://rent.591.com.tw/22413225", "photos": [PHOTO]}
    result = dispatcher_node(state, listing_tools=_fee_tools(0))
    assert result["user_profile"] == {"mgmt_fee_monthly": 0}


def test_user_mgmt_fee_wins_over_591():
    state = {
        "listing_url": "https://rent.591.com.tw/22413225",
        "photos": [PHOTO],
        "user_profile": {"mgmt_fee_monthly": 800},
    }
    result = dispatcher_node(state, listing_tools=_fee_tools(2477))
    assert result["user_profile"]["mgmt_fee_monthly"] == 800


def test_591_without_mgmt_fee_leaves_profile_alone():
    state = {"listing_url": "https://rent.591.com.tw/22413225", "photos": [PHOTO]}
    result = dispatcher_node(state, listing_tools=_fee_tools(None))
    assert "user_profile" not in result


def dispatcher_graph():
    return single_node_graph("dispatcher", dispatcher_node, SupervisorState).builder.compile(
        checkpointer=InMemorySaver()
    )


def test_rent_string_is_parsed():
    for text in ("1.8萬", "一萬八", "1萬8"):
        result = dispatcher_node({"photos": [PHOTO], "address": ADDRESS, "asking_rent_ntd": text})
        assert result["listing"].rent_ntd == 18000
        assert result["asking_rent_ntd"] == 18000


def test_negotiable_rent_means_no_asking_price():
    result = dispatcher_node(
        {"photos": [PHOTO], "address": ADDRESS, "asking_rent_ntd": "面議"}
    )  # 不會 interrupt
    assert result["listing"].rent_ntd is None
    assert result["asking_rent_ntd"] is None


@pytest.mark.parametrize("bad", ["一萬八左右", -5, 0])
def test_invalid_rent_interrupts_until_valid(bad):
    g = dispatcher_graph()
    config = {"configurable": {"thread_id": "t1"}}
    first = g.invoke({"photos": [PHOTO], "address": ADDRESS, "asking_rent_ntd": bad}, config)
    payload = first["__interrupt__"][0].value
    assert payload["fields"] == ["asking_rent_ntd"]
    assert "大於 0" in payload["reason"]

    again = g.invoke(Command(resume={"asking_rent_ntd": "還是不對"}), config)
    assert "還是不對" in again["__interrupt__"][0].value["reason"]

    result = g.invoke(Command(resume={"asking_rent_ntd": "18,000"}), config)
    assert "__interrupt__" not in result
    assert result["listing"].rent_ntd == 18000
    assert result["asking_rent_ntd"] == 18000


@pytest.mark.parametrize("answer", [{"skip": True}, {"asking_rent_ntd": ""}])
def test_invalid_rent_can_be_skipped(answer):
    g = dispatcher_graph()
    config = {"configurable": {"thread_id": "t1"}}
    g.invoke({"photos": [PHOTO], "address": ADDRESS, "asking_rent_ntd": -5}, config)
    result = g.invoke(Command(resume=answer), config)
    assert "__interrupt__" not in result
    assert result["listing"].rent_ntd is None
    assert result["asking_rent_ntd"] is None


def test_invalid_rent_in_photo_answer_is_asked_again():
    g = dispatcher_graph()
    config = {"configurable": {"thread_id": "t1"}}
    g.invoke({"address": "台北市文山區"}, config)
    second = g.invoke(Command(resume={"photos": [PHOTO], "asking_rent_ntd": 0}), config)
    assert second["__interrupt__"][0].value["fields"] == ["asking_rent_ntd"]
    result = g.invoke(Command(resume={"asking_rent_ntd": 18000}), config)
    assert result["photos"] == [PHOTO]
    assert result["listing"].rent_ntd == 18000


class FakeMaps:
    """替身地圖服務：只認得 known 裡的地址，其餘查不到。"""

    def __init__(self, known=()):
        self.known = set(known)
        self.calls: list[str] = []

    def geocode(self, address):
        self.calls.append(address)
        return (24.99, 121.57) if address in self.known else None


def graph_with(maps=None, listing_tools=None):
    def node(state):
        return dispatcher_node(state, maps=maps, listing_tools=listing_tools)

    return single_node_graph("dispatcher", node, SupervisorState).builder.compile(
        checkpointer=InMemorySaver()
    )


def test_user_rent_overrides_591_and_records_conflict():
    result = dispatcher_node(
        {
            "listing_url": "https://rent.591.com.tw/22413225",
            "photos": [PHOTO],
            "asking_rent_ntd": "18,000",
        },
        listing_tools=FakeListingTools([]),
    )
    assert result["listing"].rent_ntd == 18000
    assert result["asking_rent_ntd"] == 18000
    assert result["data_conflicts"] == [
        "租金不一致",
        "開價不一致：591 刊登 20,000 元/月，使用者提供 18,000 元/月",
    ]


def test_user_rent_equal_to_591_adds_no_conflict():
    result = dispatcher_node(
        {
            "listing_url": "https://rent.591.com.tw/22413225",
            "photos": [PHOTO],
            "asking_rent_ntd": 20000,
        },
        listing_tools=FakeListingTools([]),
    )
    assert result["data_conflicts"] == ["租金不一致"]


def test_user_address_overrides_591_address():
    result = dispatcher_node(
        {
            "listing_url": "https://rent.591.com.tw/22413225",
            "photos": [PHOTO],
            "address": "台北市大安區和平東路一段",
        },
        listing_tools=FakeListingTools([]),
    )
    assert result["listing"].address == "台北市大安區和平東路一段"
    assert (
        "地址不一致：591 刊登 台北市內湖區，使用者提供 台北市大安區和平東路一段"
        in (result["data_conflicts"])
    )


def test_photos_only_interrupts_for_address_then_locates():
    g = graph_with(maps=FakeMaps({"台北市文山區木柵路"}))
    config = {"configurable": {"thread_id": "t1"}}
    first = g.invoke({"photos": [PHOTO]}, config)
    payload = first["__interrupt__"][0].value
    assert payload["type"] == "need_input"
    assert "address" in payload["fields"]
    assert "附近" in payload["reason"]

    result = g.invoke(Command(resume={"address": "台北市文山區木柵路"}), config)
    assert "__interrupt__" not in result
    assert result["location"] == [24.99, 121.57]
    assert result["listing"].address == "台北市文山區木柵路"
    assert result["data_conflicts"] == []


def test_geocode_failure_after_answer_continues_without_second_ask():
    g = graph_with(maps=FakeMaps())
    config = {"configurable": {"thread_id": "t1"}}
    first = g.invoke({"photos": [PHOTO], "address": "火星基地"}, config)
    assert "address" in first["__interrupt__"][0].value["fields"]

    result = g.invoke(Command(resume={"address": "月球"}), config)
    assert "__interrupt__" not in result
    assert result["location"] is None
    assert result["listing"].address == "月球"
    assert result["data_conflicts"] == ["物件的完整地址（「月球」查不到位置，無法比對附近行情）"]
    assert "estimate" in result["task_plan"]


def test_address_given_without_maps_client_does_not_ask():
    result = dispatcher_node({"photos": [PHOTO], "address": ADDRESS})  # 測試環境沒有地圖金鑰
    assert result["location"] is None
    assert result["data_conflicts"] == []


def test_address_answer_overrides_591_address():
    class NoAddressTools(FakeListingTools):
        def __init__(self):
            super().__init__([])
            self.parsed.listing = self.parsed.listing.model_copy(update={"address": None})

    g = graph_with(maps=FakeMaps({"台北市內湖區麗山街"}), listing_tools=NoAddressTools())
    config = {"configurable": {"thread_id": "t1"}}
    g.invoke({"listing_url": "https://rent.591.com.tw/22413225", "photos": [PHOTO]}, config)
    result = g.invoke(Command(resume={"address": "台北市內湖區麗山街"}), config)
    assert result["listing"].address == "台北市內湖區麗山街"
    assert result["location"] == [24.99, 121.57]


def test_invalid_rent_and_missing_address_ask_in_order():
    g = graph_with(maps=FakeMaps({"台北市文山區木柵路"}))
    config = {"configurable": {"thread_id": "t1"}}
    first = g.invoke({"photos": [PHOTO], "asking_rent_ntd": "一萬八左右"}, config)
    assert first["__interrupt__"][0].value["fields"] == ["asking_rent_ntd"]

    second = g.invoke(Command(resume={"asking_rent_ntd": "18,000"}), config)
    assert "address" in second["__interrupt__"][0].value["fields"]

    result = g.invoke(Command(resume={"address": "台北市文山區木柵路"}), config)
    assert "__interrupt__" not in result
    assert result["listing"].rent_ntd == 18000
    assert result["listing"].address == "台北市文山區木柵路"
    assert result["location"] == [24.99, 121.57]
