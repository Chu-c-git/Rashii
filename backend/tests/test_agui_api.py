"""AG-UI 端點：清單、studio-inputs、以及用替身子圖驗證 SSE 事件。不呼叫外部服務。"""

import json

from ag_ui_langgraph import LangGraphAgent, add_langgraph_fastapi_endpoint
from fastapi import FastAPI
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import MemorySaver

from app.agents.chat.graph import build_chat_graph
from app.api.agui import load_studio_inputs
from app.main import app
from tests.test_chat_graph import fake_supervisor

client = TestClient(app)


def run_input(thread_id: str, messages: list, **extra) -> dict:
    return {
        "threadId": thread_id,
        "runId": f"run-{len(extra)}",
        "state": {},
        "messages": messages,
        "tools": [],
        "context": [],
        "forwardedProps": {},
        **extra,
    }


def sse_events(response) -> list[dict]:
    return [
        json.loads(line[len("data:") :])
        for line in response.text.splitlines()
        if line.startswith("data:")
    ]


def chat_client() -> TestClient:
    graph = build_chat_graph(MemorySaver(), supervisor=fake_supervisor())
    agent = LangGraphAgent(name="rashii", graph=graph, emit_interrupt_outcome=True)
    test_app = FastAPI()
    add_langgraph_fastapi_endpoint(test_app, agent, "/api/agui/rashii")
    return TestClient(test_app)


def test_agents_list():
    agents = client.get("/api/agui/agents").json()
    assert agents[0]["id"] == "rashii" and agents[0]["kind"] == "chat"
    assert [a["id"] for a in agents[1:]] == [
        "estimate",
        "0_dispatcher",
        "1_spatial",
        "2_market",
        "3_critic",
        "4_scheduler",
        "5_finance",
        "6_reporter",
    ]
    assert all(a["kind"] == "dev" for a in agents[1:])


def test_studio_inputs_reads_cases():
    cases = client.get("/api/agui/studio-inputs", params={"graph": "0_dispatcher"}).json()
    assert {c["name"] for c in cases} >= {"normal_photo_entry", "invalid_rent_format"}
    photo_case = next(c for c in cases if c["name"] == "normal_photo_entry")
    assert photo_case["has_photo_markers"] is True
    assert photo_case["graph"] == "0_dispatcher"


def test_studio_inputs_prefers_build_and_rejects_bad_graph(tmp_path):
    (tmp_path / "g").mkdir()
    (tmp_path / "g" / "c.json").write_text(
        json.dumps({"description": "d", "input": {"photos": ["@photo:x"]}}), encoding="utf-8"
    )
    (tmp_path / "_build" / "g").mkdir(parents=True)
    (tmp_path / "_build" / "g" / "c.input.json").write_text(
        json.dumps({"photos": ["data:image/jpeg;base64,AA"]}), encoding="utf-8"
    )
    (tmp_path / "_build" / "g" / "c.resume_1.json").write_text('{"skip": true}', encoding="utf-8")
    (case,) = load_studio_inputs("g", tmp_path)
    assert case["input"]["photos"][0].startswith("data:")
    assert case["resume"] == [{"skip": True}]
    assert case["has_photo_markers"] is False
    assert load_studio_inputs("../x", tmp_path) == []


def test_agui_run_streams_steps_and_interrupt_then_resumes():
    c = chat_client()
    message = {"id": "m1", "role": "user", "content": "估價"}
    events = sse_events(c.post("/api/agui/rashii", json=run_input("t1", [message])))
    assert events[0]["type"] == "RUN_STARTED" and events[-1]["type"] == "RUN_FINISHED"
    steps = [e["stepName"] for e in events if e["type"] == "STEP_STARTED"]
    assert "chat_input" in steps and "dispatcher" in steps
    outcome = events[-1]["outcome"]
    assert outcome["type"] == "interrupt"
    # interrupt() 的原始內容放在 metadata.langgraph.raw；legacy 的 on_interrupt 事件也會送出
    assert outcome["interrupts"][0]["metadata"]["langgraph"]["raw"]["type"] == "need_input"
    legacy = next(e for e in events if e["type"] == "CUSTOM" and e["name"] == "on_interrupt")
    assert json.loads(legacy["value"])["type"] == "need_input"

    resume = [
        {
            "interruptId": outcome["interrupts"][0]["id"],
            "status": "resolved",
            "payload": {"address": "台北"},
        }
    ]
    events = sse_events(c.post("/api/agui/rashii", json=run_input("t1", [message], resume=resume)))
    assert events[-1]["type"] == "RUN_FINISHED"
    assert events[-1].get("outcome", {}).get("type") != "interrupt"
    assert "chat_reply" in [e["stepName"] for e in events if e["type"] == "STEP_STARTED"]


def test_agui_recalculation_hides_structured_output_from_chat_ui():
    """chat_extract 的結構化輸出（原始 JSON）不能以文字訊息或工具呼叫串流到聊天畫面。"""
    from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
    from langchain_core.messages import AIMessage
    from langchain_core.runnables import RunnableLambda

    from app.agents.chat.graph import ChatExtraction
    from tests.test_chat_graph import REPORT, listing_591

    class StreamingExtractLLM(GenericFakeChatModel):
        def with_structured_output(self, schema, **kwargs):
            return self | RunnableLambda(lambda m: ChatExtraction.model_validate_json(m.content))

    llm = StreamingExtractLLM(messages=iter([AIMessage('{"mgmt_fee": "0"}')]))
    graph = build_chat_graph(MemorySaver(), supervisor=fake_supervisor(), llm=llm)
    graph.update_state(
        {"configurable": {"thread_id": "t-recalc"}},
        {"report": REPORT, "listing": listing_591(), "chat_mode": "followup"},
    )
    agent = LangGraphAgent(name="rashii", graph=graph)
    test_app = FastAPI()
    add_langgraph_fastapi_endpoint(test_app, agent, "/api/agui/rashii")
    message = {"id": "m1", "role": "user", "content": "管理費 0 元"}
    response = TestClient(test_app).post("/api/agui/rashii", json=run_input("t-recalc", [message]))
    events = sse_events(response)

    steps = [e["stepName"] for e in events if e["type"] == "STEP_STARTED"]
    assert steps[:2] == ["chat_input", "chat_extract"] and "finance" in steps and "report" in steps
    streamed = [e for e in events if e["type"].startswith(("TEXT_MESSAGE", "TOOL_CALL"))]
    assert "mgmt_fee" not in json.dumps(streamed, ensure_ascii=False)
    assert events[-1]["type"] == "RUN_FINISHED"
