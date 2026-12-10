"""聊天外殼圖：chat_input → rashii（總控主圖當子圖）→ chat_reply。

只負責「對話 ⇄ 總控 State」的轉換，不含分析邏輯，也不呼叫 LLM。
interrupt() 由總控主圖內的 Agent 發出，原封不動傳給前端。
"""

import re

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.graph import END, START, StateGraph

from app.agents.state import SupervisorState

URL_PATTERN = re.compile(r"https?://[\w.-]*591\.com\.tw[\w./?=&%#~+-]*")

# 每則新訊息視為一次新分析：清掉上一輪的輸出欄位（messages 與使用者輸入保留）
# query_log / critic_history 用 operator.add 累積，節點無法清空，不在此列
RESET_FIELDS: dict = {
    "listing": None,
    "location": None,
    "features": None,
    "comparables": [],
    "estimate": None,
    "critic_verdict": None,
    "critic_notes": [],
    "critic_feedback": [],
    "revision_count": 0,
    "critic_issue_count": None,
    "data_conflicts": [],
    "task_plan": [],
    "finance_result": None,
    "schedule_result": None,
    "report": None,
    "report_checks": [],
    "rerun_requests": [],
    "rerun_count": 0,
    "pending_confirmations": [],
}


class ChatState(SupervisorState, total=False):
    """聊天外殼圖的 State；目前沒有額外欄位。"""


def last_human_text(messages: list | None) -> str:
    for message in reversed(messages or []):
        if isinstance(message, HumanMessage):
            content = message.content
            if isinstance(content, list):  # 多段內容：只取文字段
                return " ".join(p["text"] for p in content if isinstance(p, dict) and p.get("text"))
            return str(content)
    return ""


def chat_input(state: ChatState) -> dict:
    """取出最後一則使用者訊息的文字與 591 網址，並重置上一輪的輸出。"""
    text = last_human_text(state.get("messages"))
    update: dict = {**RESET_FIELDS, "user_text": text}
    match = URL_PATTERN.search(text)
    if match:
        update["listing_url"] = match.group(0)
    return update


def format_reply(report: dict | None, pending: list[str]) -> str:
    if not report:
        return "這次沒有產生評估報告。"
    lines = ["## 評估結果", f"- 判斷：**{(report.get('verdict') or {}).get('label', '無法判斷')}**"]
    price = report.get("price")
    if price:
        est = price["estimate"]
        lines.append(f"- 開價：{price['asking_ntd']:,.0f} 元/月")
        lines.append(
            f"- 估價：{est['point']:,.0f} 元/月（{est['low']:,.0f}～{est['high']:,.0f}），"
            f"與開價差 {price['gap_pct']:+.1f}%"
        )
    net_total = (report.get("monthly_cost") or {}).get("net_total_ntd")
    if net_total is not None:
        lines.append(f"- 淨每月成本：{net_total:,.0f} 元/月")
    if report.get("schedule"):
        lines.append("- 已排出看房行程")
    if pending:
        lines += ["", "### 待確認", *(f"- {item}" for item in pending)]
    return "\n".join(lines)


def chat_reply(state: ChatState) -> dict:
    """把報告與待確認項目整理成一則繁中 markdown 回覆（不用 LLM）。"""
    reply = format_reply(state.get("report"), state.get("pending_confirmations") or [])
    return {"messages": [AIMessage(content=reply)]}


def build_chat_graph(checkpointer=None, supervisor=None):
    """supervisor：總控子圖（測試可換成替身）；None 時用 build_supervisor_graph()。"""
    if supervisor is None:
        from app.agents.supervisor.graph import build_supervisor_graph

        supervisor = build_supervisor_graph()

    builder = StateGraph(ChatState)
    builder.add_node("chat_input", chat_input)
    builder.add_node("rashii", supervisor)
    builder.add_node("chat_reply", chat_reply)
    builder.add_edge(START, "chat_input")
    builder.add_edge("chat_input", "rashii")
    builder.add_edge("rashii", "chat_reply")
    builder.add_edge("chat_reply", END)
    return builder.compile(checkpointer=checkpointer)
