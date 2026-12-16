"""聊天外殼圖：chat_input / chat_reply 純函式、追問分流，以及替身總控子圖（含 interrupt）。
不呼叫真的 LLM（追問用 RecordingLLM 替身）。"""

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from app.agents.chat.graph import (
    RESET_FIELDS,
    build_chat_graph,
    chat_input,
    chat_reply,
    followup_context,
    price_line,
    route_after_input,
)
from app.agents.state import SupervisorState

REPORT = {
    "verdict": {"label": "偏貴", "confidence": 0.7},
    "price": {
        "asking_ntd": 19000,
        "estimate": {"low": 15000, "point": 16500, "high": 18000},
        "gap_pct": 15.2,
        "point_gap_pct": 15.2,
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
    assert "沒有產生" in chat_reply({})["messages"][0].content


def test_chat_graph_runs_through_interrupt_and_resume():
    graph = build_chat_graph(MemorySaver(), supervisor=fake_supervisor())
    config = {"configurable": {"thread_id": "t1"}}
    first = graph.invoke({"messages": [HumanMessage("估價")]}, config)
    assert first["__interrupt__"][0].value["type"] == "need_input"

    done = graph.invoke(Command(resume={"address": "台北市文山區"}), config)
    assert done["address"] == "台北市文山區"
    assert done["report"] == REPORT
    assert "偏貴" in done["messages"][-1].content


# ---------- 追問分流 ----------


class RecordingLLM:
    """追問用的 LLM 替身：記下收到的 prompt，回傳固定答案。"""

    def __init__(self, answer: str):
        self.answer = answer
        self.prompt: list = []

    def invoke(self, prompt):
        self.prompt = prompt
        return AIMessage(self.answer)


def test_chat_input_followup_when_report_exists():
    state = {"messages": [HumanMessage("為什麼這樣判斷？")], "report": REPORT}
    assert chat_input(state) == {"chat_mode": "followup", "chat_new_photos": False}
    assert route_after_input({"chat_mode": "followup"}) == "chat_followup"


def test_chat_input_new_url_or_photos_starts_new_analysis():
    url_msg = {"messages": [HumanMessage("換這間 https://rent.591.com.tw/1")], "report": REPORT}
    photo_msg = {"messages": [HumanMessage("看照片")], "report": REPORT, "chat_new_photos": True}
    for state in (url_msg, photo_msg):
        update = chat_input(state)
        assert update["chat_mode"] == "analyze" and update["report"] is None
        assert update["chat_new_photos"] is False
        assert route_after_input(update) == "rashii"


def test_price_line_in_range_and_out_of_range():
    in_range = {"price": {"asking_ntd": 26000, "estimate": {"high": 45200}, "gap_pct": 0.0}}
    assert price_line(in_range) == "- 開價落在估價區間內"
    assert price_line(REPORT) == "- 開價高於區間上限 15.2%（比估價中位數高 15.2%）"
    low = {"price": {"asking_ntd": 9000, "estimate": {"high": 18000}, "gap_pct": 10.0}}
    assert price_line(low) == "- 開價低於區間下限 10.0%"


def test_price_line_insufficient_does_not_imply_price_is_fine():
    report = {
        "verdict": {"label": "資料不足以判斷"},
        "price": {
            "asking_ntd": 20000,
            "estimate": {"low": 11000, "point": 13999, "high": 35000},
            "gap_pct": 0.0,
            "point_gap_pct": 42.9,
        },
    }
    line = price_line(report)
    assert "比估價中位數高 42.9%" in line
    assert "落在估價區間內" not in line
    below = {**report, "price": {**report["price"], "point_gap_pct": -10.0}}
    assert "比估價中位數低 10.0%" in price_line(below)


def test_followup_context_excludes_photos():
    context = followup_context({"photos": ["data:image/jpeg;base64,AAAA"], "report": REPORT})
    assert "base64" not in context and "偏貴" in context


def test_second_message_is_followup_without_rerunning_supervisor():
    calls = []

    def report(state: SupervisorState) -> dict:
        calls.append(1)
        return {"report": REPORT}

    builder = StateGraph(SupervisorState)
    builder.add_node("report", report)
    builder.add_edge(START, "report")
    builder.add_edge("report", END)
    llm = RecordingLLM("因為開價落在估價區間內。")
    graph = build_chat_graph(MemorySaver(), supervisor=builder.compile(), llm=llm)
    config = {"configurable": {"thread_id": "t2"}}

    graph.invoke({"messages": [HumanMessage("估價")]}, config)
    # 報告彙整會 append 一則 JSON 訊息；追問時不該把它交給 LLM
    graph.update_state(config, {"messages": [AIMessage('{"raw": 1}')]})
    done = graph.invoke({"messages": [HumanMessage("判斷理由是什麼？")]}, config)

    assert len(calls) == 1
    assert done["messages"][-1].content == "因為開價落在估價區間內。"
    assert done["report"] == REPORT  # 追問不會清掉上一輪的結果
    assert "偏貴" in llm.prompt[0].content  # 分析結果放在 system prompt
    assert not any(m.content == '{"raw": 1}' for m in llm.prompt)


def test_chat_input_new_listing_url_clears_previous_user_inputs():
    state = {
        "messages": [HumanMessage("換這間 https://rent.591.com.tw/2")],
        "report": REPORT,
        "listing_url": "https://rent.591.com.tw/1",
        "asking_rent_ntd": 18000,
        "address": "台北市A區",
        "photos": ["data:image/jpeg;base64,AAAA"],
    }
    update = chat_input(state)
    assert update["listing_url"] == "https://rent.591.com.tw/2"
    assert update["asking_rent_ntd"] is None
    assert update["address"] is None
    assert update["photos"] == []


def test_chat_input_same_url_or_new_photos_keeps_user_inputs():
    base = {
        "report": REPORT,
        "listing_url": "https://rent.591.com.tw/1",
        "asking_rent_ntd": 18000,
        "address": "台北市A區",
        "photos": ["data:image/jpeg;base64,AAAA"],
    }
    same = chat_input(
        {
            **base,
            "messages": [HumanMessage("重算 https://rent.591.com.tw/1")],
            "chat_new_photos": True,
        }
    )
    assert "asking_rent_ntd" not in same and "photos" not in same and "address" not in same

    # 換網址但這一輪有附新照片：照片保留，開價與地址仍清掉
    new = chat_input(
        {
            **base,
            "messages": [HumanMessage("換 https://rent.591.com.tw/2")],
            "chat_new_photos": True,
        }
    )
    assert "photos" not in new
    assert new["asking_rent_ntd"] is None and new["address"] is None
