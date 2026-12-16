"""總控主圖中報告彙整的檢查與退回行為（用 test_supervisor_graph 的替身子圖）。"""

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from app.agents.supervisor.graph import build_supervisor_graph
from tests.test_supervisor_graph import (
    BASE_INPUT,
    PHOTO,
    build,
    stub_estimate,
    stub_scheduler,
)


def test_empty_finance_result_is_pending_not_done_and_no_commute_question():
    g = build_supervisor_graph(
        checkpointer=InMemorySaver(),
        estimate=stub_estimate([]),
        finance=lambda state: {},
        scheduler=stub_scheduler([]),
    )
    result = g.invoke(BASE_INPUT, {"configurable": {"thread_id": "empty-finance"}})

    assert "__interrupt__" not in result  # 問通勤地址也沒用，不 interrupt
    assert "每月真實成本尚未試算" in result["pending_confirmations"]
    check = next(c for c in result["report_checks"] if c["check"] == "每月真實成本")
    assert not check["passed"]


def _build(commute_ntd, warnings=None):
    e, f, s = [], [], []
    return build(e, f, s, commute_ntd=commute_ntd, warnings=warnings), e, f


def test_skip_resume_does_not_rerun_and_ends():
    """R3：resume {"skip": true} → 不退回、直接出報告。"""
    g, e, f = _build(None, warnings=["請補熱水器照片"])
    config = {"configurable": {"thread_id": "skip-r3"}}
    first = g.invoke(BASE_INPUT, config)
    assert first["__interrupt__"][0].value["type"] == "fill_gaps"

    result = g.invoke(Command(resume={"skip": True}), config)
    assert result["rerun_requests"] == []
    assert result["report"] is not None and "__interrupt__" not in result
    assert result.get("rerun_count", 0) == 0
    assert (len(e), len(f)) == (1, 1)
    assert "請補熱水器照片" in result["pending_confirmations"]


def test_blank_commute_address_does_not_rerun_finance():
    """R3：回答沒有新資料（空白地址）→ 財務不重跑，問題列入待確認。
    （通勤缺口只在沒有地址時才會問，所以「與原值相同」的情形由 apply_answer 的節點測試涵蓋。）"""
    g, e, f = _build(None)
    config = {"configurable": {"thread_id": "blank-address"}}
    g.invoke(BASE_INPUT, config)
    result = g.invoke(Command(resume={"user_profile": {"commute_address": "  "}}), config)
    assert len(f) == 1 and result["rerun_requests"] == []
    assert any("通勤" in p for p in result["pending_confirmations"])


def test_existing_photo_resume_does_not_rerun_estimate():
    g, e, f = _build(500, warnings=["請補熱水器照片"])
    config = {"configurable": {"thread_id": "same-photo"}}
    g.invoke(BASE_INPUT, config)
    result = g.invoke(Command(resume={"photos": [PHOTO]}), config)
    assert e == [1] and len(f) == 1
    assert result["rerun_requests"] == []
