"""總控主圖：用替身子圖測試流程形狀（平行、報告彙整、退回補齊上限），不呼叫 LLM。"""

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command

from app.agents.graph import build_graph
from app.agents.market.graph import build_market_graph
from app.agents.market.tool_client import LocalMarketTools
from app.agents.scheduler.state import SchedulerState
from app.agents.state import CriticIssue, Listing, PropertyFeatures, RentEstimate, RentState
from app.agents.supervisor.graph import (
    build_supervisor_graph,
    make_estimate_node,
    schedule_input,
)
from tests.conftest import make_photo
from tests.test_market_graph import _base_features, _sample_row
from tests.test_real_estate import FakeRepo

PHOTO = make_photo()
BASE_INPUT = {"photos": [PHOTO], "address": "台北市文山區", "asking_rent_ntd": 19000}


def stub_estimate(calls: list, warnings: list[str] | None = None):
    def run(state: RentState) -> dict:
        calls.append(len(state.get("photos") or []))
        return {
            "features": PropertyFeatures(warnings=warnings or []),
            "estimate": RentEstimate(low=15000, high=18000, point=16500, confidence=0.7),
            "critic_verdict": "approve",
            "critic_history": [f"第 {len(calls)} 次估價：approve"],
        }

    b = StateGraph(RentState)
    b.add_node("run", run)
    b.add_edge(START, "run")
    b.add_edge("run", END)
    return b.compile()


def stub_scheduler(seen: list):
    def run(state: SchedulerState) -> dict:
        seen.append(state["candidates"])
        return {"status": "done", "recommendation": {"kind": "base", "summary": "週六 14:00"}}

    b = StateGraph(SchedulerState)
    b.add_node("run", run)
    b.add_edge(START, "run")
    b.add_edge("run", END)
    return b.compile()


def stub_finance(calls: list, commute_ntd: int | None = 500):
    def run(state) -> dict:
        calls.append(1)
        known = (state.get("user_profile") or {}).get("commute_address")
        # commute_ntd 參數沿用舊名：有值代表通勤已算出（通勤只算時間，改用通勤分鐘數表示）
        minutes = 25 if known or commute_ntd else None
        return {
            "monthly_cost": {"commute_ntd": None, "net_total_ntd": 19840},
            "finance_results": [{"commute_one_way_minutes": minutes}],
        }

    return run


def build(estimate_calls, finance_calls, scheduler_seen, **kw):
    return build_supervisor_graph(
        checkpointer=InMemorySaver(),
        estimate=stub_estimate(estimate_calls, kw.get("warnings")),
        finance=stub_finance(finance_calls, kw.get("commute_ntd", 500)),
        scheduler=stub_scheduler(scheduler_seen),
    )


def task_steps(g, inputs, config) -> dict[str, list[int]]:
    """每個節點在第幾個 superstep 執行（debug 串流）。"""
    steps: dict[str, list[int]] = {}
    for event in g.stream(inputs, config, stream_mode="debug"):
        if event["type"] == "task":
            steps.setdefault(event["payload"]["name"], []).append(event["step"])
    return steps


def test_finance_and_scheduler_run_in_parallel_then_report_once():
    e, f, s = [], [], []
    g = build(e, f, s)
    config = {"configurable": {"thread_id": "parallel"}}
    steps = task_steps(g, {**BASE_INPUT, "schedule_request": {"constraints": {}}}, config)

    assert steps["finance"] == steps["scheduler"]  # 同一個 superstep
    assert len(steps["report"]) == 1
    assert steps["report"][0] > steps["finance"][0]

    result = g.get_state(config).values
    assert result["report"]["verdict"]["label"] == "開價偏高"
    assert result["report"]["schedule"]["summary"] == "週六 14:00"
    assert result["messages"][-1].type == "ai"  # A2A 回覆


def test_no_schedule_request_skips_scheduler():
    e, f, s = [], [], []
    g = build(e, f, s)
    config = {"configurable": {"thread_id": "no-schedule"}}
    steps = task_steps(g, BASE_INPUT, config)
    assert "scheduler" not in steps and s == []
    assert "finance" in steps


def test_estimate_history_is_not_duplicated():
    e, f, s = [], [], []
    g = build(e, f, s)
    config = {"configurable": {"thread_id": "history"}}
    result = g.invoke(BASE_INPUT, config)
    assert result["critic_history"] == ["第 1 次估價：approve"]


def test_estimate_rerun_resets_critic_state():
    """N3：report 退回重估是新一輪審查，不能沿用上一輪的退回次數、意見與判決。"""
    seen = []

    def run(state: RentState) -> dict:
        seen.append(
            {
                k: state.get(k)
                for k in (
                    "critic_issue_count",
                    "revision_count",
                    "critic_notes",
                    "critic_feedback",
                    "critic_verdict",
                )
            }
        )
        return {"critic_verdict": "approve"}

    b = StateGraph(RentState)
    b.add_node("run", run)
    b.add_edge(START, "run")
    b.add_edge("run", END)

    # 模擬上一輪已退回到上限的殘留狀態
    leftover = {
        "photos": [PHOTO],
        "critic_issue_count": 1,
        "revision_count": 2,
        "critic_notes": ["上一輪的意見"],
        "critic_feedback": [
            CriticIssue(
                target="features",
                code="low_feature_confidence",
                field="building_type",
                message="上一輪的意見",
            )
        ],
        "critic_verdict": "escalate",
    }
    make_estimate_node(b.compile())(leftover, {})

    assert seen == [
        {
            "critic_issue_count": None,
            "revision_count": 0,
            "critic_notes": [],
            "critic_feedback": [],
            "critic_verdict": None,
        }
    ]


def test_estimate_subgraph_receives_location_and_listing():
    """F1：任務分派算出的座標與刊登資料要能進到估價小圖，市場分析才找得到比較案例。"""
    seen = []

    def run(state: RentState) -> dict:
        seen.append((state.get("location"), state.get("listing")))
        return {"critic_verdict": "approve"}

    b = StateGraph(RentState)
    b.add_node("run", run)
    b.add_edge(START, "run")
    b.add_edge("run", END)
    listing = Listing(source="user", rent_ntd=15000, address="台北市文山區指南路二段64號")
    make_estimate_node(b.compile())(
        {"photos": [PHOTO], "location": [24.987, 121.576], "listing": listing}, {}
    )
    assert seen == [([24.987, 121.576], listing)]


def test_photo_entry_runs_real_estimate_graph(monkeypatch):
    """T1：用真的估價小圖（只換掉 Gemini 與市場資料），確認座標一路傳到市場分析。

    替身子圖測不到 F1（座標沒傳進估價小圖）這類轉接錯誤，所以這裡要跑真的圖。
    """

    class FakeLLM:  # 空間鑑識的 Gemini 替身
        def with_structured_output(self, schema):
            return self

        def invoke(self, messages):
            return _base_features()

    class RecordingTools(LocalMarketTools):  # 市場分析的 MCP 替身，記下收到的座標
        def __init__(self):
            super().__init__(
                FakeRepo(rows=[_sample_row(i, rent=15000 + i * 300) for i in range(5)])
            )
            self.locations = []

        def query_comparables(self, lat, lng, **kwargs):
            self.locations.append([lat, lng])
            return super().query_comparables(lat, lng, **kwargs)

    class FakeMaps:
        def geocode(self, address):
            return (24.987, 121.576)

    monkeypatch.setattr("app.agents.spatial.node.get_llm", lambda *a, **k: FakeLLM())
    tools = RecordingTools()
    g = build_supervisor_graph(
        checkpointer=InMemorySaver(),
        estimate=build_graph(market=build_market_graph(tools=tools)),
        finance=stub_finance([]),
        scheduler=stub_scheduler([]),
        maps=FakeMaps(),
    )
    result = g.invoke(BASE_INPUT, {"configurable": {"thread_id": "real-estimate"}})

    assert tools.locations and tools.locations[0] == [24.987, 121.576]
    assert len(result["comparables"]) > 0
    assert result["estimate"] is not None
    assert result["report"] is not None


def test_unimplemented_finance_goes_to_pending():
    def not_ready(state):
        raise NotImplementedError

    g = build_supervisor_graph(
        checkpointer=InMemorySaver(),
        estimate=stub_estimate([]),
        finance=not_ready,
        scheduler=stub_scheduler([]),
    )
    result = g.invoke(BASE_INPUT, {"configurable": {"thread_id": "finance-todo"}})
    assert result["finance_result"] is None
    assert "每月真實成本尚未試算" in result["pending_confirmations"]


def test_missing_commute_asks_user_then_reruns_finance_only():
    e, f, s = [], [], []
    g = build(e, f, s, commute_ntd=None)
    config = {"configurable": {"thread_id": "commute"}}
    first = g.invoke(BASE_INPUT, config)
    assert first["__interrupt__"][0].value["type"] == "fill_gaps"

    result = g.invoke(Command(resume={"user_profile": {"commute_address": "信義區"}}), config)
    assert len(f) == 2  # 財務精算重跑一次
    assert len(e) == 1  # 估價不重跑
    assert result["rerun_count"] == 1
    assert result["report"] is not None


def test_photo_gap_reruns_estimate_at_most_once():
    e, f, s = [], [], []
    g = build(e, f, s, warnings=["請補熱水器照片"])
    config = {"configurable": {"thread_id": "photo"}}
    g.invoke(BASE_INPUT, config)
    result = g.invoke(Command(resume={"photos": [make_photo(size=(41, 30))]}), config)

    assert e == [1, 2]  # 第二次估價帶著補上的照片
    assert len(f) == 2  # 估價重跑後，財務跟著重跑
    assert "請補熱水器照片" in result["pending_confirmations"]  # 第二次不再退回
    assert "__interrupt__" not in result
    # N3：兩輪估價後歷程各一筆，不重複
    assert result["critic_history"] == ["第 1 次估價：approve", "第 2 次估價：approve"]


def test_user_skips_gap_question_finishes_with_pending():
    e, f, s = [], [], []
    g = build(e, f, s, commute_ntd=None)
    config = {"configurable": {"thread_id": "skip"}}
    g.invoke(BASE_INPUT, config)
    result = g.invoke(Command(resume={"skip": True}), config)
    assert len(f) == 1
    assert any("通勤" in p for p in result["pending_confirmations"])


def test_schedule_input_merges_user_candidate():
    state = {
        "listing": {"source": "591", "source_id": "R1", "rent_ntd": 19000, "address": "A"},
        "estimate": {"point": 16500},
        "schedule_request": {
            "candidates": [{"listing_id": "R1", "must_see": True}, {"listing_id": "R2"}],
        },
    }
    request = schedule_input(state)
    first = request["candidates"][0]
    assert first["estimated_rent_ntd"] == 16500 and first["must_see"] is True
    assert [c["listing_id"] for c in request["candidates"]] == ["R1", "R2"]
    assert request["constraints"] == {}
