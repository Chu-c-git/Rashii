"""行程管家的語言理解、長期記憶與思考紀錄。LLM 一律用假的，不連任何外部服務。"""

import uuid
from datetime import datetime

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from app.agents.scheduler.finance_channel import LocalFinanceReviewer
from app.agents.scheduler.graph import build_scheduler_graph
from app.agents.scheduler.language import (
    LandlordReply,
    RequestFields,
    interpret_landlord_reply,
    interpret_request,
)
from app.agents.scheduler.memory import InMemoryPreferenceMemory
from app.agents.scheduler.tool_client import LocalSchedulingTools
from tests.test_scheduler_graph import EmptyRepository

NOW = datetime(2026, 11, 22, 20, 0)  # 星期日
START = [24.99, 121.54]
NEAR = [25.00, 121.55]
FAR = [25.03, 121.56]


class FakeLLM:
    """模擬共用 LLM：with_structured_output(...).invoke(...) 回傳指定結果，或丟出錯誤。"""

    def __init__(self, result=None, error: Exception | None = None):
        self.result, self.error, self.prompts = result, error, []

    def with_structured_output(self, schema):
        return self

    def invoke(self, prompt):
        self.prompts.append(prompt)
        if self.error:
            raise self.error
        return self.result


@pytest.fixture(autouse=True)
def no_llm(monkeypatch):
    """預設沒有設定 LLM（和沒填 GEMINI_MODEL 時一樣）；個別測試再換成假的。"""

    def missing():
        raise RuntimeError("請在 .env 設定 GEMINI_MODEL")

    monkeypatch.setattr("app.agents.llm.get_llm", missing)


def use_llm(monkeypatch, result=None, error=None) -> FakeLLM:
    fake = FakeLLM(result, error)
    monkeypatch.setattr("app.agents.llm.get_llm", lambda: fake)
    return fake


# ---------- 使用者的需求描述 ----------


def test_request_is_interpreted_and_validated(monkeypatch):
    fake = use_llm(
        monkeypatch,
        RequestFields(
            date="2026-11-28",
            available_from="13:00",
            available_until="17:00",
            start_address="政大",
            mode="transit",
            allow_taxi=False,
            hourly_wage_ntd=250,
            must_see=["採光一房"],
        ),
    )
    out = interpret_request("這週六下午一點到五點，從政大出發，不搭計程車，採光一房一定要看", NOW)
    assert out["source"] == "llm"
    assert out["constraints"] == {
        "date": "2026-11-28",
        "available_from": "13:00",
        "available_until": "17:00",
        "start_address": "政大",
        "mode": "transit",
        "allow_taxi": False,
        "hourly_wage_ntd": 250.0,
    }
    assert out["must_see"] == ["採光一房"]
    assert "2026-11-22（星期日）" in fake.prompts[0]  # 相對日期要依今天換算


def test_invalid_llm_values_are_dropped(monkeypatch):
    use_llm(
        monkeypatch,
        RequestFields(date="2020-01-01", available_from="18:00", available_until="13:00"),
    )
    out = interpret_request("隨便寫", NOW)
    assert out["constraints"] == {}  # 過去的日期、開始晚於結束都不採用


def test_request_falls_back_to_rules_without_llm():
    assert interpret_request("下午兩點到五點可以", NOW) == {
        "constraints": {"available_from": "14:00", "available_until": "17:00"},
        "must_see": [],
        "source": "rule",
    }
    assert interpret_request("五點前要結束", NOW)["constraints"] == {"available_until": "17:00"}
    assert interpret_request("幫我排一下", NOW)["source"] == "none"


# ---------- 房東的回覆 ----------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("改三點半可以嗎？", {"appointment": "15:30"}),
        ("14:00 可以", {"appointment": "14:00"}),
        ("下午2點到4點都可以", {"window": ["14:00", "16:00"], "appointment": None}),
        ("那天不行喔，不好意思", {"unavailable": True}),
    ],
)
def test_landlord_reply_rules(text, expected):
    assert interpret_landlord_reply(text) == expected


def test_mixed_landlord_reply_needs_llm():
    assert interpret_landlord_reply("三點不行，四點可以") is None  # 沒有 LLM：看不懂


def test_landlord_reply_uses_llm_and_validates(monkeypatch):
    use_llm(monkeypatch, LandlordReply(kind="appointment", start="16:00"))
    assert interpret_landlord_reply("三點不行，四點可以") == {"appointment": "16:00"}
    use_llm(monkeypatch, LandlordReply(kind="appointment", start="99:99"))
    assert interpret_landlord_reply("三點不行，四點可以") is None
    use_llm(monkeypatch, error=TimeoutError("網路逾時"))
    assert interpret_landlord_reply("三點不行，四點可以") is None


# ---------- 整張圖 ----------


def new_graph(memory=None):
    return build_scheduler_graph(
        InMemorySaver(),
        tools=LocalSchedulingTools(),
        finance=LocalFinanceReviewer(),
        repo=EmptyRepository(),
        memory=memory or InMemoryPreferenceMemory(),
    )


def run(graph, inputs):
    config = {"configurable": {"thread_id": str(uuid.uuid4())}}
    return config, graph.invoke(inputs, config)


def test_message_fills_missing_conditions_but_form_wins(monkeypatch):
    use_llm(
        monkeypatch,
        RequestFields(available_from="13:00", available_until="17:00", must_see=["木質暖宅"]),
    )
    graph = new_graph()
    _, result = run(
        graph,
        {
            "constraints": {"start_location": START, "available_from": "14:00"},
            "candidates": [
                {"listing_id": "A", "title": "採光一房", "location": NEAR},
                {"listing_id": "B", "title": "木質暖宅", "location": FAR},
            ],
            "request_text": "五點前要結束，木質暖宅一定要看",
        },
    )
    assert result["constraints"]["available_from"] == "14:00"  # 表單填的優先
    assert result["constraints"]["available_until"] == "17:00"  # 表單沒填，採用描述
    assert [c.get("must_see", False) for c in result["candidates"]] == [False, True]
    assert any("從你的描述解讀出" in a for a in result["assumptions"])
    assert result["trace"][0]["node"] == "interpret"


def test_trace_explains_each_step():
    _, result = run(
        new_graph(),
        {
            "constraints": {
                "start_location": START,
                "available_from": "13:30",
                "available_until": "14:20",
                "allow_split_days": False,
            },
            "candidates": [
                {
                    "listing_id": "A",
                    "location": NEAR,
                    "appointment": "14:00",
                    "monthly_cost_ntd": 18250,
                },
                {
                    "listing_id": "B",
                    "location": [24.995, 121.548],
                    "appointment": "14:00",
                    "monthly_cost_ntd": 21180,
                },
            ],
        },  # fmt: skip
    )
    nodes = [step["node"] for step in result["trace"]]
    assert nodes[:3] == ["enrich", "understand", "plan"]
    assert "negotiate" in nodes and nodes[-1] == "recommend"
    negotiation = next(s for s in result["trace"] if s["node"] == "negotiate")
    assert "財務精算" in negotiation["detail"]


def conflicting_trip(graph):
    return run(
        graph,
        {
            "constraints": {
                "start_location": START,
                "available_from": "12:40",
                "available_until": "18:00",
                "hourly_wage_ntd": 200,
            },
            "candidates": [
                {"listing_id": "A", "location": NEAR, "appointment": "13:00"},
                {"listing_id": "B", "title": "木質暖宅", "location": FAR, "appointment": "13:45"},
            ],
        },  # fmt: skip
    )


def test_landlord_reply_is_understood_and_replanned():
    graph = new_graph()
    config, result = conflicting_trip(graph)
    assert result["__interrupt__"][0].value["recommendation"]["kind"] != "base"

    reply = {"landlord_reply": {"listing_id": "B", "text": "改兩點半可以嗎？"}}
    result = graph.invoke(Command(resume=reply), config)
    paused = result["__interrupt__"][0].value
    assert paused["recommendation"]["kind"] == "base"  # 改到 14:30 後全部排得進
    assert any("解讀為：約在 14:30" in a for a in paused["assumptions"])
    assert result["replan_count"] == 1


def test_unclear_landlord_reply_asks_again_without_replanning():
    graph = new_graph()
    config, _ = conflicting_trip(graph)
    reply = {"landlord_reply": {"listing_id": "B", "text": "再說吧"}}
    result = graph.invoke(Command(resume=reply), config)
    paused = result["__interrupt__"][0].value
    assert paused["type"] == "confirm"
    assert "看不懂房東對「木質暖宅」的回覆" in paused["notice"]
    assert result.get("replan_count", 0) == 0

    final = graph.invoke(Command(resume={"choice": "recommended"}), config)
    assert final["status"] == "done"
    assert not final["reply_notice"]


def test_memory_remembers_what_user_provided_not_defaults():
    memory = InMemoryPreferenceMemory()
    graph = new_graph(memory)
    base = {"candidates": [{"listing_id": "A", "location": NEAR, "appointment": "14:00"}]}

    # 第一次：使用者提供出發地與時薪
    config, _ = run(
        graph,
        {**base, "user_id": "u1", "constraints": {"start_location": START, "hourly_wage_ntd": 300}},
    )
    graph.invoke(Command(resume={"choice": "recommended"}), config)
    assert memory.get("u1")["hourly_wage_ntd"] == 300
    assert "allow_taxi" not in memory.get("u1")  # 預設值不記

    # 第二次：什麼都沒填，沿用上次
    _, result = run(graph, {**base, "user_id": "u1", "constraints": {}})
    assert result["constraints"]["start_location"] == START
    assert result["constraints"]["hourly_wage_ntd"] == 300
    assert any("沿用你上次的設定" in a for a in result["assumptions"])

    # 沒提供時薪的使用者：基本工資是預設值，不會被記住
    config, _ = run(graph, {**base, "user_id": "u2", "constraints": {"start_location": START}})
    graph.invoke(Command(resume={"choice": "recommended"}), config)
    assert "hourly_wage_ntd" not in memory.get("u2")
