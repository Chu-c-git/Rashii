"""行程管家先查資料庫補齊物件資料（enrich），查不到的才問使用者。"""

import uuid

from langgraph.checkpoint.memory import InMemorySaver

from app.agents.scheduler.finance_channel import LocalFinanceReviewer
from app.agents.scheduler.graph import build_scheduler_graph
from app.agents.scheduler.node import enrich_node
from app.agents.scheduler.tool_client import LocalSchedulingTools
from app.data.repository import RepositoryError

START = [24.99, 121.54]


class FakeRepository:
    def __init__(self, listings=None, area=None, fail=False):
        self.listings = listings or {}
        self.area = area
        self.fail = fail
        self.lookups: list[str] = []

    def get_listing(self, listing_id):
        if self.fail:
            raise RepositoryError("連不上")
        self.lookups.append(listing_id)
        return self.listings.get(listing_id)

    def area_median_rent(self, lat, lng, room_type):
        return self.area


LISTING = {
    "listing_id": "591001",
    "lat": 25.0,
    "lng": 121.55,
    "room_type": "獨立套房",
    "area_ping": 8.0,
    "rent_twd_per_month": 16500.0,
    "status": "active",
}
AREA = {"level": "h3", "month": "2026-10-01", "n": 12, "median_rent_twd_per_month": 18000.0}


def test_fills_location_room_type_and_rent_from_database():
    repo = FakeRepository({"591001": LISTING}, AREA)
    out = enrich_node({"candidates": [{"listing_id": "591001"}]}, repo)
    candidate = out["candidates"][0]
    assert candidate["location"] == [25.0, 121.55]
    assert candidate["room_type"] == "獨立套房"
    assert candidate["asking_rent_ntd"] == 16500
    assert candidate["estimated_rent_ntd"] == 18000  # 用所在六角網格的中位數暫代
    assert any("取自 591 物件資料" in n for n in out["data_notes"])
    assert any("六角網格" in n and "12 筆" in n for n in out["data_notes"])


def test_does_not_overwrite_values_given_by_user_or_other_agents():
    repo = FakeRepository({"591001": LISTING}, AREA)
    given = {
        "listing_id": "591001",
        "location": [25.01, 121.56],
        "room_type": "整層住家",
        "asking_rent_ntd": 30000,
        "estimated_rent_ntd": 28000,  # 市場分析 Agent 已估價
    }
    state = {"candidates": [given]}
    out = enrich_node(state, repo)
    assert out["data_notes"] == [] and "candidates" not in out  # 資料齊全：不查也不改
    assert state["candidates"][0] == given
    assert repo.lookups == []


def test_database_error_does_not_stop_planning():
    out = enrich_node({"candidates": [{"listing_id": "X"}]}, FakeRepository(fail=True))
    assert out["candidates"] == [{"listing_id": "X"}]
    assert any("暫時無法查詢" in n for n in out["data_notes"])


def test_no_database_configured_is_a_no_op():
    out = enrich_node({"candidates": [{"listing_id": "X"}]}, None)
    assert out["data_notes"] == [] and "candidates" not in out


def test_scheduler_plans_without_asking_when_database_knows_the_listing():
    graph = build_scheduler_graph(
        InMemorySaver(),
        tools=LocalSchedulingTools(),
        finance=LocalFinanceReviewer(),
        repo=FakeRepository({"591001": LISTING}, AREA),
    )
    config = {"configurable": {"thread_id": str(uuid.uuid4())}}
    result = graph.invoke(
        {
            "constraints": {"start_location": START, "hourly_wage_ntd": 200},
            "candidates": [{"listing_id": "591001", "title": "採光套房"}],
        },
        config,
    )
    paused = result["__interrupt__"][0].value
    assert paused["type"] == "confirm"  # 不需要再問位置
    assert any("取自 591 物件資料" in a for a in paused["assumptions"])
    visit = result["visits"][0]
    assert visit["duration"] == 15  # 獨立套房
    assert visit["priority_reason"].startswith("開價 16,500 元不高於估價 18,000 元")


class FakeMaps:
    def __init__(self, places):
        self.places = places

    def geocode(self, address):
        return self.places.get(address)


def test_geocodes_start_and_listing_addresses():
    maps = FakeMaps({"政大": (24.9873, 121.5763), "景美站": (24.9929, 121.5408)})
    state = {
        "constraints": {"start_address": "政大"},
        "candidates": [{"listing_id": "X", "address": "景美站"}],
    }
    out = enrich_node(state, FakeRepository(), maps)
    assert out["constraints"]["start_location"] == [24.9873, 121.5763]
    assert out["candidates"][0]["location"] == [24.9929, 121.5408]
    assert any("由地址「政大」換算" in n for n in out["data_notes"])


def test_unknown_address_is_reported_and_left_for_user():
    out = enrich_node(
        {"constraints": {"start_address": "火星"}, "candidates": []}, FakeRepository(), FakeMaps({})
    )
    assert "constraints" not in out
    assert any("找不到出發地的地址「火星」" in n for n in out["data_notes"])


def test_user_answer_with_address_is_geocoded_on_the_next_round():
    graph = build_scheduler_graph(
        InMemorySaver(),
        tools=LocalSchedulingTools(),
        finance=LocalFinanceReviewer(),
        repo=FakeRepository(),
        maps=FakeMaps({"景美站": (24.9929, 121.5408)}),
    )
    config = {"configurable": {"thread_id": str(uuid.uuid4())}}
    result = graph.invoke(
        {"constraints": {"start_location": START}, "candidates": [{"listing_id": "X"}]}, config
    )
    assert result["__interrupt__"][0].value["type"] == "need_info"  # 不知道 X 在哪

    from langgraph.types import Command

    result = graph.invoke(Command(resume={"candidates": {"X": {"address": "景美站"}}}), config)
    assert result["__interrupt__"][0].value["type"] == "confirm"
    assert result["candidates"][0]["location"] == [24.9929, 121.5408]
