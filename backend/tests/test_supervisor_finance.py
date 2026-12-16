"""總控主圖搭配真正的 finance_node：通勤地址由同一個 maps 替身轉座標，不呼叫網路。"""

from langgraph.checkpoint.memory import InMemorySaver

from app.agents.supervisor.graph import build_supervisor_graph
from app.tools import commute
from tests.test_supervisor_graph import BASE_INPUT, stub_estimate


class FakeMaps:
    """物件地址與通勤地址回不同座標，通勤時間才不會是 0。"""

    def geocode(self, address):
        return (25.04, 121.51) if "通勤" in address else (24.987, 121.576)


def test_supervisor_with_real_finance_node_fills_commute_minutes(monkeypatch):
    monkeypatch.setattr(commute, "_default_api_key", lambda: "")  # 通勤時間走估算，不打網路
    g = build_supervisor_graph(
        checkpointer=InMemorySaver(),
        estimate=stub_estimate([]),
        maps=FakeMaps(),
    )
    state = {**BASE_INPUT, "user_profile": {"commute_address": "通勤大樓"}}
    result = g.invoke(state, {"configurable": {"thread_id": "finance-real"}})

    finance_result = result["finance_result"]
    assert finance_result["monthly_cost"]["rent_ntd"] == 19000
    assert finance_result["monthly_cost"]["commute_ntd"] is None
    assert isinstance(finance_result["finance_results"][0]["commute_one_way_minutes"], int)
