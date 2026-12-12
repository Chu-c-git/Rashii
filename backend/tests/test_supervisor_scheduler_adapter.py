"""總控圖的行程管家轉接節點（SC1、SC2）。"""

from app.agents.supervisor.graph import listing_candidate
from tests.test_supervisor_graph import BASE_INPUT, build, task_steps


def test_invalid_schedule_request_is_reported_without_running_scheduler():
    e, f, s = [], [], []
    g = build(e, f, s)
    config = {"configurable": {"thread_id": "invalid-schedule"}}
    bad = {"candidates": [{"listing_id": "A", "appointment": "下午兩點"}]}
    task_steps(g, {**BASE_INPUT, "schedule_request": bad}, config)
    result = g.get_state(config).values["schedule_result"]
    assert result["status"] == "invalid_request"
    assert any("下午兩點" in err for err in result["errors"])
    assert s == []  # 格式錯不執行行程管家


def test_photo_entry_listing_gets_readable_title():
    with_address = listing_candidate({"listing": {"source": "user", "address": "文山區景文街"}})
    assert with_address["listing_id"] == "this-listing"
    assert with_address["title"] == "文山區景文街"
    assert listing_candidate({"listing": {"source": "user"}})["title"] == "本物件"
    from_591 = listing_candidate({"listing": {"source": "591", "source_id": "R1"}})
    assert "title" not in from_591  # 591 物件沒有地址時沿用編號
