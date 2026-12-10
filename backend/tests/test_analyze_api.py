"""總控主圖 API：送出 → 停下來問使用者 → 回答後接續 → 拿到報告。用替身子圖，不連外部服務。"""

import pytest
from fastapi.testclient import TestClient

from app.api.analyze import get_analyze_graph
from app.main import app
from tests.test_supervisor_graph import BASE_INPUT, PHOTO, build


@pytest.fixture
def calls():
    return {"estimate": [], "finance": [], "scheduler": []}


@pytest.fixture
def client(calls):
    # 財務算不出通勤費 → 報告彙整會 interrupt 問通勤地址
    graph = build(calls["estimate"], calls["finance"], calls["scheduler"], commute_ntd=None)
    app.dependency_overrides[get_analyze_graph] = lambda: graph
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_start_interrupt_resume_returns_report(client, calls):
    res = client.post("/api/analyze", json=BASE_INPUT)
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "interrupted"
    assert body["interrupt"]["type"] == "fill_gaps"
    assert body["report"] is None

    done = client.post(
        f"/api/analyze/{body['thread_id']}/resume",
        json={"answer": {"user_profile": {"commute_address": "信義區"}}},
    )
    assert done.status_code == 200
    result = done.json()
    assert result["status"] == "done"
    assert result["report"]["verdict"]["label"] == "開價偏高"
    assert len(calls["finance"]) == 2  # 補了通勤地址，財務重跑


def test_no_photos_asks_for_input_first(client):
    res = client.post("/api/analyze", json={"address": "台北市文山區", "asking_rent_ntd": 19000})
    body = res.json()
    assert body["status"] == "interrupted"
    assert body["interrupt"]["type"] == "need_input"
    assert "photos" in body["interrupt"]["fields"]

    nxt = client.post(
        f"/api/analyze/{body['thread_id']}/resume", json={"answer": {"photos": [PHOTO]}}
    )
    assert nxt.json()["interrupt"]["type"] == "fill_gaps"  # 補照後往下跑到報告彙整


def test_skip_finishes_with_pending(client):
    thread_id = client.post("/api/analyze", json=BASE_INPUT).json()["thread_id"]
    done = client.post(f"/api/analyze/{thread_id}/resume", json={"answer": {"skip": True}}).json()
    assert done["status"] == "done"
    assert any("通勤" in p for p in done["pending_confirmations"])

    again = client.post(f"/api/analyze/{thread_id}/resume", json={"answer": {"skip": True}})
    assert again.status_code == 409


def test_unknown_thread_returns_404(client):
    res = client.post("/api/analyze/not-a-thread/resume", json={"answer": {"skip": True}})
    assert res.status_code == 404


@pytest.mark.parametrize(
    "body",
    [
        {},  # 沒有任何入口
        {"asking_rent_ntd": 18000},  # 只有開價
        {"address": "台北市", "asking_rent_ntd": -1},
    ],
)
def test_invalid_request_returns_422(client, body):
    assert client.post("/api/analyze", json=body).status_code == 422


def test_empty_answer_returns_422(client):
    thread_id = client.post("/api/analyze", json=BASE_INPUT).json()["thread_id"]
    res = client.post(f"/api/analyze/{thread_id}/resume", json={"answer": {}})
    assert res.status_code == 422
