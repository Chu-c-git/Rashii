"""行程管家 API：開始規劃 → 停下來等使用者 → 回覆後接續。不連任何外部服務。"""

import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver

from app.agents.scheduler.finance_channel import LocalFinanceReviewer
from app.agents.scheduler.graph import build_scheduler_graph
from app.agents.scheduler.tool_client import LocalSchedulingTools
from app.api.schedule import get_schedule_graph
from app.main import app
from tests.test_scheduler_graph import EmptyRepository

START = [24.99, 121.54]
NEAR = [25.00, 121.55]
FAR = [25.03, 121.56]

REQUEST = {
    "constraints": {
        "start_location": START,
        "available_from": "13:00",
        "available_until": "18:00",
        "date": "2026-11-28",
        "hourly_wage_ntd": 200,
    },
    "candidates": [
        {"listing_id": "A", "title": "採光一房", "location": NEAR, "room_type": "套房",
         "appointment": "13:30"},
        {"listing_id": "B", "location": FAR, "room_type": "整層住家", "appointment": "15:00"},
    ],
}  # fmt: skip


@pytest.fixture(autouse=True)
def no_llm(monkeypatch):
    """不呼叫真的 LLM（就算 .env 有設定模型也一樣）。"""

    def missing():
        raise RuntimeError("測試不使用 LLM")

    monkeypatch.setattr("app.agents.llm.get_llm", missing)


@pytest.fixture
def client():
    graph = build_scheduler_graph(
        InMemorySaver(),
        tools=LocalSchedulingTools(),
        finance=LocalFinanceReviewer(),
        repo=EmptyRepository(),
    )
    app.dependency_overrides[get_schedule_graph] = lambda: graph
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_start_returns_route_then_confirm_finishes_with_calendar(client):
    res = client.post("/api/schedule", json=REQUEST)
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "awaiting_confirmation"
    assert body["start"] == START
    route = [(s["listing_id"], s["title"], s["arrival"], s["leave"]) for s in body["route"]]
    assert route == [("A", "採光一房", "13:30", "13:45"), ("B", "B", "15:00", "15:30")]
    assert body["recommendation"]["kind"] == "base"

    done = client.post(f"/api/schedule/{body['thread_id']}/resume", json={"choice": "recommended"})
    assert done.status_code == 200
    assert done.json()["status"] == "done"
    assert len(done.json()["itinerary"]) == 2
    assert done.json()["ics"].count("BEGIN:VEVENT") == 2

    again = client.post(f"/api/schedule/{body['thread_id']}/resume", json={"choice": "base"})
    assert again.status_code == 409  # 已經結束


def test_need_info_then_user_supplies_location(client):
    req = {"constraints": {"start_location": START}, "candidates": [{"listing_id": "X"}]}
    body = client.post("/api/schedule", json=req).json()
    assert body["status"] == "need_info"
    assert body["questions"]

    answer = {"candidates": {"X": {"location": NEAR}}}
    res = client.post(f"/api/schedule/{body['thread_id']}/resume", json=answer)
    assert res.json()["status"] == "awaiting_confirmation"
    assert res.json()["route"][0]["listing_id"] == "X"


def test_user_can_cancel(client):
    body = client.post("/api/schedule", json=REQUEST).json()
    res = client.post(f"/api/schedule/{body['thread_id']}/resume", json={"cancel": True})
    assert res.json()["status"] == "cancelled"


def test_unknown_thread_and_empty_reply_are_rejected(client):
    assert client.post("/api/schedule/nope/resume", json={"cancel": True}).status_code == 404
    body = client.post("/api/schedule", json=REQUEST).json()
    assert client.post(f"/api/schedule/{body['thread_id']}/resume", json={}).status_code == 422
    mixed = {"choice": "recommended", "cancel": True}  # 同時採用又取消，意思矛盾
    assert client.post(f"/api/schedule/{body['thread_id']}/resume", json=mixed).status_code == 422


def test_trace_message_and_landlord_reply_through_api(client):
    req = {**REQUEST, "message": "五點前結束", "user_id": "api-user"}
    body = client.post("/api/schedule", json=req).json()
    assert body["status"] == "awaiting_confirmation"
    assert [s["node"] for s in body["trace"]][:2] == ["interpret", "enrich"]

    reply = {"landlord_reply": {"listing_id": "B", "text": "改四點可以嗎"}}
    res = client.post(f"/api/schedule/{body['thread_id']}/resume", json=reply).json()
    assert res["status"] == "awaiting_confirmation"
    assert [s for s in res["route"] if s["listing_id"] == "B"][0]["arrival"] == "16:00"

    unclear = {"landlord_reply": {"listing_id": "B", "text": "再說吧"}}
    res = client.post(f"/api/schedule/{body['thread_id']}/resume", json=unclear).json()
    assert res["notice"] and res["status"] == "awaiting_confirmation"


def test_request_needs_at_least_one_candidate(client):
    assert client.post("/api/schedule", json={"candidates": []}).status_code == 422
