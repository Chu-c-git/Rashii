"""聊天外殼圖：

    chat_input ─┬─ 需要新分析 → rashii（總控主圖當子圖）→ chat_reply
                └─ 追問       → chat_followup（只根據已有的分析結果回答）

需要新分析：還沒有報告、訊息裡有 591 網址、或這次有附照片（前端送 chat_new_photos=True）。
interrupt() 由總控主圖內的 Agent 發出，原封不動傳給前端。
"""

import json
import re
from typing import Literal

from fastapi.encoders import jsonable_encoder
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph

from app.agents.state import SupervisorState

URL_PATTERN = re.compile(r"https?://[\w.-]*591\.com\.tw[\w./?=&%#~+-]*")

# 每次新分析：清掉上一輪的輸出欄位（messages 與使用者輸入保留）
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

# 追問時提供給 LLM 的分析結果欄位（不含照片 base64）
FOLLOWUP_CONTEXT_KEYS = (
    "listing",
    "features",
    "estimate",
    "comparables",
    "critic_notes",
    "critic_history",
    "data_conflicts",
    "finance_result",
    "schedule_result",
    "report",
    "pending_confirmations",
)
MAX_COMPARABLES = 10
MAX_HISTORY = 8  # 追問時帶入的最近對話則數

FOLLOWUP_PROMPT = """你是 Rashii 租屋評估助理。使用者正在追問「上一次的分析結果」。
規則：
- 只能根據下方的分析資料回答，用繁體中文，簡潔、條列優先。
- 所有數字（租金、區間、百分比、坪數、距離）只能引用資料裡已有的值，不可自行計算或推估新數字。
- 資料裡沒有的內容就直接說沒有，不要猜。
- 使用者若想分析另一間物件，請他貼新的 591 網址或上傳照片。

分析資料（JSON）：
{context}"""


class ChatState(SupervisorState, total=False):
    """聊天外殼圖的 State：在總控 State 之外加上聊天分流用的欄位（不屬於團隊 State 約定）。"""

    chat_mode: Literal["analyze", "followup"]
    chat_new_photos: bool  # 前端這次有附照片時設為 True；chat_input 讀完即清除


def message_text(message) -> str:
    content = message.content
    if isinstance(content, list):  # 多段內容：只取文字段
        return " ".join(p["text"] for p in content if isinstance(p, dict) and p.get("text"))
    return str(content)


def last_human_text(messages: list | None) -> str:
    for message in reversed(messages or []):
        if isinstance(message, HumanMessage):
            return message_text(message)
    return ""


def chat_input(state: ChatState) -> dict:
    """判斷這則訊息要重新分析還是追問；重新分析時取出 591 網址並重置上一輪的輸出。"""
    text = last_human_text(state.get("messages"))
    match = URL_PATTERN.search(text)
    if state.get("report") and not match and not state.get("chat_new_photos"):
        return {"chat_mode": "followup", "chat_new_photos": False}

    update: dict = {
        **RESET_FIELDS,
        "chat_mode": "analyze",
        "chat_new_photos": False,
        "user_text": text,
    }
    if match:
        update["listing_url"] = match.group(0)
        # 同一個對話串會連續分析多間物件：換網址時，上一間的開價、地址、照片不能留給新物件
        # （dispatcher 會讓使用者填的值優先於 591）。這一輪才附的照片（chat_new_photos）保留
        changed = match.group(0) != state.get("listing_url")
        if changed and (state.get("report") or state.get("listing_url")):
            for key in ("asking_rent_ntd", "address"):
                if state.get(key) is not None:
                    update[key] = None
            if state.get("photos") and not state.get("chat_new_photos"):
                update["photos"] = []
    return update


def route_after_input(state: ChatState) -> str:
    return "chat_followup" if state.get("chat_mode") == "followup" else "rashii"


def price_line(report: dict) -> str | None:
    """開價與估價的比較；gap_pct 是「超出區間」的百分比，落在區間內為 0。

    point_gap_pct 是相對點估計的差距；判斷為「資料不足以判斷」時，不說開價在區間內就沒問題。
    """
    price = report.get("price")
    if not price:
        return None
    point_gap = price.get("point_gap_pct")
    point_text = None
    if point_gap is not None:
        side = "高" if point_gap > 0 else "低"
        point_text = (
            "與估價中位數相同" if point_gap == 0 else f"比估價中位數{side} {abs(point_gap):.1f}%"
        )
    if (report.get("verdict") or {}).get("label") == "資料不足以判斷":
        note = "（估價區間過寬或信心不足，不判斷開價高低）"
        return f"- {point_text or '開價與估價的差距無法判斷'}{note}"
    if price["gap_pct"] == 0:
        line = "- 開價落在估價區間內"
    else:
        side = "高於區間上限" if price["asking_ntd"] > price["estimate"]["high"] else "低於區間下限"
        line = f"- 開價{side} {price['gap_pct']:.1f}%"
    return f"{line}（{point_text}）" if point_text else line


def chat_reply(state: ChatState) -> dict:
    """把報告與待確認項目整理成一則繁中 markdown 回覆（不用 LLM）。"""
    report = state.get("report")
    if not report:
        return {"messages": [AIMessage(content="這次沒有產生評估報告。")]}
    lines = ["## 評估結果", f"- 判斷：**{(report.get('verdict') or {}).get('label', '無法判斷')}**"]
    price = report.get("price")
    if price:
        est = price["estimate"]
        lines.append(f"- 開價：{price['asking_ntd']:,.0f} 元/月")
        lines.append(f"- 估價：{est['point']:,.0f} 元/月（{est['low']:,.0f}～{est['high']:,.0f}）")
        lines.append(price_line(report))
    net_total = (report.get("monthly_cost") or {}).get("net_total_ntd")
    if net_total is not None:
        lines.append(f"- 淨每月成本：{net_total:,.0f} 元/月")
    if report.get("schedule"):
        lines.append("- 已排出看房行程")
    if pending := state.get("pending_confirmations"):
        lines += ["", "### 待確認", *(f"- {item}" for item in pending)]
    lines += ["", "想知道判斷理由或比較案例，可以直接追問。"]
    return {"messages": [AIMessage(content="\n".join(lines))]}


def followup_context(state: ChatState) -> str:
    """整理追問用的分析資料：Pydantic 物件轉成 JSON，比較案例只取前幾筆。"""
    data = {k: state[k] for k in FOLLOWUP_CONTEXT_KEYS if state.get(k)}
    if "comparables" in data:
        data["comparables"] = data["comparables"][:MAX_COMPARABLES]
    return json.dumps(jsonable_encoder(data), ensure_ascii=False)


def is_json_message(message) -> bool:
    """報告彙整會 append 一則 JSON 字串的 AIMessage（給程式讀），不放進追問的對話。"""
    return isinstance(message, AIMessage) and message_text(message).lstrip().startswith(("{", "["))


def make_followup_node(llm=None):
    """追問節點：只用已有的分析結果回答，數字一律引用資料、不讓 LLM 計算。llm 可注入（測試用）。"""

    def chat_followup(state: ChatState) -> dict:
        from app.agents.llm import get_llm

        history = [m for m in state.get("messages") or [] if not is_json_message(m)]
        prompt = [
            SystemMessage(FOLLOWUP_PROMPT.format(context=followup_context(state))),
            *history[-MAX_HISTORY:],
        ]
        # 直接回傳 LLM 的訊息：AG-UI 串流時用的是同一個 message id，重包一則會讓前端顯示兩次
        return {"messages": [(llm or get_llm()).invoke(prompt)]}

    return chat_followup


def build_chat_graph(checkpointer=None, supervisor=None, llm=None):
    """supervisor：總控子圖；llm：追問用的模型（測試可換成替身）。None 時用預設。"""
    if supervisor is None:
        from app.agents.supervisor.graph import build_supervisor_graph

        supervisor = build_supervisor_graph()

    builder = StateGraph(ChatState)
    builder.add_node("chat_input", chat_input)
    builder.add_node("rashii", supervisor)
    builder.add_node("chat_reply", chat_reply)
    builder.add_node("chat_followup", make_followup_node(llm))
    builder.add_edge(START, "chat_input")
    builder.add_conditional_edges("chat_input", route_after_input, ["rashii", "chat_followup"])
    builder.add_edge("rashii", "chat_reply")
    builder.add_edge("chat_reply", END)
    builder.add_edge("chat_followup", END)
    return builder.compile(checkpointer=checkpointer)
