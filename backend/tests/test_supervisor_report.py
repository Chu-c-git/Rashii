"""總控主圖中報告彙整的檢查與退回行為（用 test_supervisor_graph 的替身子圖）。"""

from langgraph.checkpoint.memory import InMemorySaver

from app.agents.supervisor.graph import build_supervisor_graph
from tests.test_supervisor_graph import BASE_INPUT, stub_estimate, stub_scheduler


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
