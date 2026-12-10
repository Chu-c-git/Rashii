"""聊天外殼圖：chat_input / chat_reply 純函式，以及替身總控子圖（含 interrupt）。不呼叫 LLM。"""

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from app.agents.chat.graph import (
    RESET_FIELDS,
    build_chat_graph,
    chat_input,
    chat_reply,
    format_reply,
)
from app.agents.state import SupervisorState

REPORT = {
    "verdict": {"label": "偏貴", "confidence": 0.7},
    "price": {
        "asking_ntd": 19000,
        "estimate": {"low": 15000, "point": 16500, "high": 18000},
        "gap_pct": 15.2,
    },
    "monthly_cost": {"net_total_ntd": 21000},
}


def fake_supervisor():
    """dispatcher 先 interrupt 問地址，拿到答案後 report 寫出報告。"""

    def dispatcher(state: SupervisorState) -> dict:
        answer = interrupt({"type": "need_input", "reason": "缺地址", "fields": ["address"]})
        return {"address": answer["address"]}

    def report(state: SupervisorState) -> dict:
        return {"report": REPORT, "pending_confirmations": ["確認管理費"]}

    builder = StateGraph(SupervisorState)
    builder.add_node("dispatcher", dispatcher)
    builder.add_node("report", report)
    builder.add_edge(START, "dispatcher")
    builder.add_edge("dispatcher", "report")
    builder.add_edge("report", END)
    return builder.compile()


def test_chat_input_extracts_text_and_url_and_resets():
    state = {
        "messages": [
            HumanMessage("舊的"),
            AIMessage("回覆"),
            HumanMessage("幫我看 https://rent.591.com.tw/22408110，謝謝"),
        ],
        "report": {"old": 1},
        "rerun_count": 2,
    }
    update = chat_input(state)
    assert update["user_text"].startswith("幫我看")
    assert update["listing_url"] == "https://rent.591.com.tw/22408110"
    assert update["report"] is None and update["rerun_count"] == 0
    assert "photos" not in update and "messages" not in update  # 使用者輸入與對話保留


def test_chat_input_without_url_keeps_listing_url_untouched():
    update = chat_input({"messages": [HumanMessage("你好")]})
    assert update["user_text"] == "你好"
    assert "listing_url" not in update
    assert set(RESET_FIELDS) <= set(update)


def test_chat_input_multipart_content():
    msg = HumanMessage(content=[{"type": "text", "text": "看這個"}, {"type": "image_url"}])
    assert chat_input({"messages": [msg]})["user_text"] == "看這個"


def test_chat_reply_formats_report_and_pending():
    reply = chat_reply({"report": REPORT, "pending_confirmations": ["確認管理費"]})
    text = reply["messages"][0].content
    assert "偏貴" in text and "19,000" in text and "16,500" in text and "21,000" in text
    assert "確認管理費" in text


def test_chat_reply_without_report():
    assert "沒有產生" in format_reply(None, [])


def test_chat_graph_runs_through_interrupt_and_resume():
    graph = build_chat_graph(MemorySaver(), supervisor=fake_supervisor())
    config = {"configurable": {"thread_id": "t1"}}
    first = graph.invoke({"messages": [HumanMessage("估價")]}, config)
    assert first["__interrupt__"][0].value["type"] == "need_input"

    done = graph.invoke(Command(resume={"address": "台北市文山區"}), config)
    assert done["address"] == "台北市文山區"
    assert done["report"] == REPORT
    assert "偏貴" in done["messages"][-1].content
