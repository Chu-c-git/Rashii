"""聊天外殼圖：chat_input / chat_reply 純函式、追問分流，以及替身總控子圖（含 interrupt）。
不呼叫真的 LLM（追問用 RecordingLLM 替身）。"""

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from app.agents.chat.graph import (
    EXTRACT_FAILED_REPLY,
    RESET_FIELDS,
    ChatExtraction,
    build_chat_graph,
    chat_input,
    chat_reply,
    extraction_updates,
    followup_context,
    price_line,
    route_after_input,
)
from app.agents.dispatcher.node import rent_conflict_text
from app.agents.state import Listing, SupervisorState
from app.tools import commute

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
    assert chat_input(state) == {
        "chat_mode": "followup",
        "chat_new_photos": False,
        "chat_applied": [],
    }
    assert route_after_input({"chat_mode": "followup"}) == "chat_extract"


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
    llm = ExtractLLM(ChatExtraction(), "因為開價落在估價區間內。")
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


# ---------- 補充資料重算 ----------


class ExtractLLM(RecordingLLM):
    """抽取 + 追問兩用替身：with_structured_output 回傳固定的抽取結果（或丟錯）。"""

    def __init__(self, extraction: ChatExtraction | Exception | None = None, answer="追問回答"):
        super().__init__(answer)
        self.extraction = extraction
        self.extract_prompt: list = []
        self.metadata: dict = {}

    def with_structured_output(self, schema):
        return self

    def with_config(self, **kwargs):
        self.metadata = kwargs.get("metadata", {})
        return self

    def invoke(self, prompt):
        if self.extraction is None or "資料擷取器" not in str(prompt[0].content):
            return super().invoke(prompt)
        self.extract_prompt = prompt
        if isinstance(self.extraction, Exception):
            raise self.extraction
        return self.extraction


def listing_591(rent=15000) -> Listing:
    return Listing(source="591", source_id="R1", rent_ntd=rent, address="台北市文山區")


def recalc_graph(llm, calls: dict):
    def supervisor(state: SupervisorState) -> dict:
        calls["supervisor"] = calls.get("supervisor", 0) + 1
        return {}

    builder = StateGraph(SupervisorState)
    builder.add_node("report", supervisor)
    builder.add_edge(START, "report")
    builder.add_edge("report", END)
    return build_chat_graph(MemorySaver(), supervisor=builder.compile(), llm=llm)


def followup_input(text="管理費 0 元，租金 14,000", **extra) -> dict:
    return {
        "messages": [AIMessage("請補管理費"), HumanMessage(text)],
        "report": REPORT,
        "listing": listing_591(),
        "data_conflicts": ["其他矛盾"],
        "user_profile": {"commute_address": "通勤大樓"},
        **extra,
    }


def run_followup(extraction, graph_input=None, thread="r1"):
    llm = ExtractLLM(extraction)
    calls: dict = {}
    graph = recalc_graph(llm, calls)
    config = {"configurable": {"thread_id": thread}}
    done = graph.invoke(graph_input or followup_input(), config)
    return done, llm, calls, graph, config


def test_question_goes_to_followup_without_recalculating():
    done, llm, calls, *_ = run_followup(ChatExtraction())
    assert done["messages"][-1].content == "追問回答"
    assert "supervisor" not in calls and "finance_result" not in done
    assert llm.metadata == {"emit-messages": False, "emit-tool-calls": False}
    assert "請補管理費" in llm.extract_prompt[0].content


def test_supplied_fee_and_rent_recalculate_with_real_finance(monkeypatch):
    monkeypatch.setattr(commute, "_default_api_key", lambda: "")
    done, _, calls, *_ = run_followup(ChatExtraction(mgmt_fee="0", asking_rent="14,000"))
    assert "supervisor" not in calls  # 總控不重跑
    assert done["user_profile"]["mgmt_fee_monthly"] == 0
    assert done["user_profile"]["commute_address"] == "通勤大樓"
    assert done["asking_rent_ntd"] == 14000 and done["listing"].rent_ntd == 14000
    assert done["rerun_requests"] == [] and done["rerun_count"] == 1
    cost = done["report"]["monthly_cost"]
    assert isinstance(cost["net_total_ntd"], int | float)
    reply = done["messages"][-1].content
    assert reply.startswith("已依你補充的資訊重算：管理費 0 元/月、開價 14,000 元/月")
    assert "評估結果" in reply


def test_rent_equal_to_591_clears_conflict_and_different_keeps_one():
    old = f"{rent_conflict_text(15000, 16000)}"
    base = followup_input(
        data_conflicts=["其他矛盾", old], listing=listing_591(16000), asking_rent_ntd=16000
    )
    done, *_ = run_followup(ChatExtraction(asking_rent="15000"), base)
    assert done["data_conflicts"] == ["其他矛盾"]

    done, *_ = run_followup(ChatExtraction(asking_rent="1.4萬"), base)
    assert done["data_conflicts"] == ["其他矛盾", rent_conflict_text(15000, 14000)]

    # 沒有舊的矛盾筆：591 物件的舊刊登價就是 X
    done, *_ = run_followup(ChatExtraction(asking_rent="14000"))
    assert done["data_conflicts"] == ["其他矛盾", rent_conflict_text(15000, 14000)]


def test_unchanged_values_unparsable_or_invalid_go_to_followup():
    state = followup_input(user_profile={"mgmt_fee_monthly": 500})
    for extraction in (
        ChatExtraction(mgmt_fee="500", asking_rent="15000"),
        ChatExtraction(mgmt_fee="很多", asking_rent="面議", occupants=0, monthly_kwh=-5),
    ):
        done, _, calls, *_ = run_followup(extraction, state)
        assert done["messages"][-1].content == "追問回答" and "supervisor" not in calls
        assert "finance_result" not in done


def test_extraction_failure_asks_to_resend_and_changes_nothing():
    """抽取失敗時不交給追問 LLM：它可能聲稱「已更新」，但資料其實沒變。"""
    done, llm, calls, graph, config = run_followup(RuntimeError("503"))
    assert done["messages"][-1].content == EXTRACT_FAILED_REPLY
    assert llm.prompt == []  # 追問沒有執行
    assert done["listing"].rent_ntd == 15000 and done["data_conflicts"] == ["其他矛盾"]
    assert "supervisor" not in calls and "finance_result" not in done

    # 下一輪恢復正常：失敗狀態不殘留
    llm.extraction = ChatExtraction(mgmt_fee="0")
    again = graph.invoke({"messages": [HumanMessage("管理費 0")]}, config)
    assert again["user_profile"]["mgmt_fee_monthly"] == 0
    assert again["messages"][-1].content.startswith("已依你補充的資訊重算")


def test_applied_line_is_not_repeated_next_turn():
    done, llm, _, graph, config = run_followup(ChatExtraction(mgmt_fee="0"))
    assert done["messages"][-1].content.startswith("已依你補充的資訊重算")
    llm.extraction = ChatExtraction()
    again = graph.invoke({"messages": [HumanMessage("謝謝")]}, config)
    assert again["chat_applied"] == [] and again["messages"][-1].content == "追問回答"


def test_new_url_drops_listing_profile_keys_but_keeps_tenant_keys():
    update = chat_input(
        {
            "messages": [HumanMessage("換這間 https://rent.591.com.tw/2")],
            "report": REPORT,
            "listing_url": "https://rent.591.com.tw/1",
            "user_profile": {
                "mgmt_fee_monthly": 0,
                "is_self_reported_rooftop": True,
                "commute_address": "通勤大樓",
                "student_category": "general",
            },
        }
    )
    assert update["user_profile"] == {"commute_address": "通勤大樓", "student_category": "general"}


def test_long_history_does_not_matter():
    history = [m for i in range(10) for m in (HumanMessage(f"q{i}"), AIMessage(f"a{i}"))]
    state = followup_input()
    state["messages"] = [*history, *state["messages"]]
    done, *_ = run_followup(ChatExtraction(mgmt_fee="0"), state)
    assert done["user_profile"]["mgmt_fee_monthly"] == 0


def test_no_subsidy_status_is_not_treated_as_general_student():
    none = ChatExtraction(student_category="none")
    assert extraction_updates(none, {"user_profile": {"occupants": 1}}) == ({}, [])
    # 先前填過身分，後來說沒有：清掉身分並重算
    state = {"user_profile": {"student_category": "general", "occupants": 1}}
    updates, applied = extraction_updates(none, state)
    assert updates == {"user_profile": {"occupants": 1}} and applied == ["無補貼身分"]
    assert state["user_profile"]["student_category"] == "general"  # 不改動傳入的 state


def test_followup_context_includes_user_supplied_details():
    context = followup_context({"user_profile": {"mgmt_fee_monthly": 1200}, "report": REPORT})
    assert "mgmt_fee_monthly" in context and "1200" in context
