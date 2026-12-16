"""聊天外殼圖：

    chat_input ─┬─ 需要新分析 → rashii（總控主圖當子圖）→ chat_reply
                ├─ 貼了兩筆以上不同的 591 網址 → schedule_prepare → scheduler → schedule_reply
                ├─ 只有行程結果（沒有報告）的追問 → chat_followup
                └─ 追問 → chat_extract ─┬─ 使用者補了資料 → finance → report → chat_reply
                                        ├─ 沒有 → chat_followup（只根據已有的分析結果回答）
                                        └─ 抽取失敗 → 結束（請使用者重傳，資料不變）

需要新分析：還沒有報告、訊息裡有 591 網址、或這次有附照片（前端送 chat_new_photos=True）。
多筆網址只排行程、不估價；抓 591 的 schedule_prepare 與會 interrupt 的 scheduler 分成兩個節點：
interrupt 恢復時 LangGraph 會從被中斷節點的開頭重跑，抓取放在前一個節點才不會重複。
追問時使用者若補了缺的資料（管理費、開價、通勤地點…），chat_extract 抽出後只重跑 finance 與 report。
interrupt() 由總控主圖內的 Agent 發出，原封不動傳給前端。
"""

import json
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from typing import Literal

from fastapi.encoders import jsonable_encoder
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field

from app.agents.dispatcher.node import rent_conflict_text
from app.agents.finance.node import finance_node
from app.agents.reporter.checks import field_of
from app.agents.reporter.node import MAX_RERUNS, reporter_node
from app.agents.scheduler.graph import scheduler_graph
from app.agents.scheduler.request_check import check_schedule_request
from app.agents.state import SupervisorState
from app.agents.supervisor.graph import make_finance_node
from app.tools.input_parsing import is_negotiable, parse_fee_ntd, parse_rent_ntd
from app.tools.listing_extractor import parse_591_id
from app.tools.subsidy import StudentCategory

logger = logging.getLogger(__name__)

URL_PATTERN = re.compile(r"https?://[\w.-]*591\.com\.tw[\w./?=&%#~+-]*")
MAX_SCHEDULE_LISTINGS = 8  # 一次最多排幾間；超過的網址略過並告知使用者
MAX_FETCH_WORKERS = 4  # 同時抓 591 頁面的執行緒數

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
    "user_profile",  # 使用者補充的管理費、通勤地點等
    "finance_result",
    "schedule_request",  # 行程追問要知道使用者貼了哪些物件（含沒排進行程的）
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
- 看房行程（順序、時間、地點、沒排進去的物件）只根據 schedule_result 與 schedule_request 回答。
- 使用者若想改看房條件（日期、時間、出發地），請他把 591 網址連同新條件重新貼一次。
- 使用者若想補資料重算，可以直接輸入缺的資訊（管理費、開價、通勤地點…），不必重貼網址。
- 你不能更新資料或重算。使用者這則訊息若提供了新數值，代表系統沒有套用：
  請直說沒有更新，請他寫清楚項目與金額再傳一次；不可聲稱已更新，也不可自己算出新的總額。
- 數字以下方分析資料為準；先前對話中的數字若與它不同，不要引用。

分析資料（JSON）：
{context}"""


EXTRACT_FAILED_REPLY = (
    "AI 服務暫時無法回應，這則訊息還沒有處理，分析資料也沒有變更。請稍後再傳一次。"
)
EXTRACT_PROMPT = """你是資料擷取器，只判斷使用者「最後一則訊息」有沒有提供租屋評估要用的資料。
規則：
- 只抄寫使用者明確提供的值；金額照原文抄寫（例如「1.4萬」），不要換算、不要推估。
- 使用者是在提問（例如「管理費是多少？」）、或沒有提供新資料時，所有欄位都填 null。
- 下方「助理上一則回覆」只用來理解使用者在回答什麼，不能當成使用者提供的資料。

助理上一則回覆：
{assistant}"""

# 讓 ag_ui_langgraph 不要把結構化輸出的原始 JSON 與工具呼叫串流到聊天畫面
HIDDEN_FROM_CHAT = {"emit-messages": False, "emit-tool-calls": False}
# 只屬於「這一間物件」的 user_profile 欄位；換物件時要清掉（通勤地點等使用者自己的資料保留）
LISTING_PROFILE_KEYS = ("mgmt_fee_monthly", "is_self_reported_rooftop")
CATEGORY_LABELS = {
    "general": "一般生",
    "social_disadvantaged": "社會弱勢",
    "economic_disadvantaged": "經濟弱勢",
}
RENT_CONFLICT_PATTERN = re.compile(r"^開價不一致：591 刊登 ([\d,]+) 元/月")


class ChatExtraction(BaseModel):
    """使用者最後一則訊息提供的資料；沒提到的欄位一律 None。"""

    asking_rent: str | None = Field(None, description="使用者提供的開價（元/月），照原文抄寫")
    mgmt_fee: str | None = Field(None, description="使用者提供的管理費（元/月），照原文抄寫")
    commute_address: str | None = Field(None, description="通勤地點（公司或學校地址）")
    student_category: StudentCategory | Literal["none"] | None = Field(
        None,
        description=(
            "學生補貼身分：none=明確表示沒有補貼身分（例如「補貼身分：無」「不是學生」）、general=一般學生、social_disadvantaged=社會弱勢（原住民、身心障礙等）、"
            "economic_disadvantaged=經濟弱勢（低收、中低收入戶）；沒提到身分時為 None"
        ),
    )
    is_taipei_registered: bool | None = Field(None, description="是否設籍台北市")
    is_self_reported_rooftop: bool | None = Field(None, description="是否為頂樓加蓋")
    occupants: int | None = Field(None, description="同住人數（人）")
    monthly_kwh: float | None = Field(None, description="每月用電度數（度）")


class ChatState(SupervisorState, total=False):
    """聊天外殼圖的 State：在總控 State 之外加上聊天分流用的欄位（不屬於團隊 State 約定）。"""

    chat_mode: Literal["analyze", "followup", "schedule"]
    # 最近一次分析是「多筆網址排行程」；之後改走估價時要清掉 schedule_request
    chat_schedule_turn: bool
    # 超過上限、沒有納入行程的網址；schedule 輪次由 chat_input 寫入
    schedule_ignored_urls: list[str]
    chat_new_photos: bool  # 前端這次有附照片時設為 True；chat_input 讀完即清除
    chat_applied: list[str]  # 這一輪依使用者補充重算時套用的項目；chat_input 每輪清空
    chat_extract_failed: bool  # 這一輪抽取失敗；chat_extract 每次都會覆寫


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


def schedule_links(text: str) -> list[dict]:
    """訊息裡的 591 租屋網址轉成 [{"id", "url"}]：依物件編號去重（同物件不同網域只算一筆）。"""
    links: dict[str, str] = {}
    for url in URL_PATTERN.findall(text):
        listing_id = parse_591_id(url)
        if listing_id is not None:
            links.setdefault(listing_id, url)
    return [{"id": i, "url": u} for i, u in links.items()]


def clear_listing_inputs(state: ChatState) -> dict:
    """換物件時要清掉的使用者輸入：舊物件的開價、地址、照片、管理費與頂加不能套到新物件。

    這一輪才附的照片（chat_new_photos）與通勤地點等使用者自己的資料保留。
    """
    update: dict = {k: None for k in ("asking_rent_ntd", "address") if state.get(k) is not None}
    if state.get("photos") and not state.get("chat_new_photos"):
        update["photos"] = []
    profile = state.get("user_profile")
    if profile and any(k in profile for k in LISTING_PROFILE_KEYS):
        update["user_profile"] = {k: v for k, v in profile.items() if k not in LISTING_PROFILE_KEYS}
    return update


def chat_input(state: ChatState) -> dict:
    """判斷這則訊息要排行程、重新分析還是追問；重新分析時取出 591 網址並重置上一輪的輸出。"""
    text = last_human_text(state.get("messages"))
    match = URL_PATTERN.search(text)
    links = schedule_links(text)
    if len(links) >= 2:  # 兩間以上：只排行程，不估價；單筆網址與照片照舊
        return {
            **RESET_FIELDS,
            # 行程會清掉 report，之後貼單筆網址時就看不出換了物件，所以在這裡先清舊物件的輸入
            **clear_listing_inputs(state),
            "chat_mode": "schedule",
            "chat_schedule_turn": True,
            "chat_new_photos": False,
            "chat_applied": [],
            "user_text": text,
            "schedule_request": None,
            "schedule_ignored_urls": [x["url"] for x in links[MAX_SCHEDULE_LISTINGS:]],
        }
    has_result = bool(state.get("report") or state.get("schedule_result"))
    if has_result and not match and not state.get("chat_new_photos"):
        return {"chat_mode": "followup", "chat_new_photos": False, "chat_applied": []}

    update: dict = {
        **RESET_FIELDS,
        "chat_mode": "analyze",
        "chat_schedule_turn": False,
        "chat_new_photos": False,
        "chat_applied": [],
        "user_text": text,
    }
    # 上一輪是聊天外殼排的行程：它的 schedule_request 不能讓這次估價的 plan_tasks 又跑一次行程管家
    # （呼叫端自己帶進來的 schedule_request 不是這裡寫的，照舊保留）
    if state.get("chat_schedule_turn") and state.get("schedule_request") is not None:
        update["schedule_request"] = None
    if match:
        update["listing_url"] = match.group(0)
        # 同一個對話串會連續分析多間物件：換網址時，上一間的開價、地址、照片不能留給新物件
        # （dispatcher 會讓使用者填的值優先於 591）。這一輪才附的照片（chat_new_photos）保留
        # 排行程的輪次不寫 listing_url，所以這裡比的是「上一次估價」的網址，不會被行程干擾
        changed = match.group(0) != state.get("listing_url")
        if changed and (state.get("report") or state.get("listing_url")):
            update.update(clear_listing_inputs(state))
    return update


def route_after_input(state: ChatState) -> str:
    mode = state.get("chat_mode")
    if mode == "schedule":
        return "schedule_prepare"
    if mode != "followup":
        return "rashii"
    # 只有行程結果、沒有報告：不能走 chat_extract（它會重跑財務）
    if state.get("schedule_result") and not state.get("report"):
        return "chat_followup"
    return "chat_extract"


def route_after_extract(state: ChatState) -> str:
    if state.get("chat_extract_failed"):
        return END
    return "finance" if state.get("chat_applied") else "chat_followup"


def rent_conflicts(conflicts: list[str], old_rent: int | None, new_rent: int, is_591: bool):
    """依新開價改寫「開價不一致」那一筆；其他矛盾原樣保留。

    591 刊登價 X：優先取舊那筆的 X；沒有舊筆時，591 物件的 X 就是舊的刊登價。
    """
    listed = None
    for item in conflicts:
        if match := RENT_CONFLICT_PATTERN.match(item):
            listed = int(match.group(1).replace(",", ""))
    if listed is None and is_591:
        listed = old_rent
    kept = [c for c in conflicts if not RENT_CONFLICT_PATTERN.match(c)]
    if listed is None or listed == new_rent:
        return kept
    return [*kept, rent_conflict_text(listed, new_rent)]


def extraction_updates(extraction: ChatExtraction, state: ChatState) -> tuple[dict, list[str]]:
    """把抽出的值轉成 State 更新與「已套用」說明；只收看得懂且與目前不同的值（純函式）。"""
    updates: dict = {}
    applied: list[str] = []
    profile = dict(state.get("user_profile") or {})

    def set_profile(key: str, value, label: str) -> None:
        if value is not None and profile.get(key) != value:
            profile[key] = value
            applied.append(label)

    fee = parse_fee_ntd(extraction.mgmt_fee)
    if fee is not None and fee != parse_fee_ntd(profile.get("mgmt_fee_monthly")):
        set_profile("mgmt_fee_monthly", fee, f"管理費 {fee:,} 元/月")

    rent = None if is_negotiable(extraction.asking_rent) else parse_rent_ntd(extraction.asking_rent)
    listing = state.get("listing")
    old_rent = state.get("asking_rent_ntd")
    if old_rent is None:
        old_rent = field_of(listing, "rent_ntd")
    if rent is not None and rent != old_rent:
        updates["asking_rent_ntd"] = rent
        if listing is not None:
            listing_rent = field_of(listing, "rent_ntd")
            updates["listing"] = (
                {**listing, "rent_ntd": rent}
                if isinstance(listing, dict)
                else listing.model_copy(update={"rent_ntd": rent})
            )
            updates["data_conflicts"] = rent_conflicts(
                list(state.get("data_conflicts") or []),
                listing_rent,
                rent,
                field_of(listing, "source") == "591",
            )
        applied.append(f"開價 {rent:,} 元/月")

    address = (extraction.commute_address or "").strip()
    if address:
        set_profile("commute_address", address, f"通勤地點 {address}")
    if extraction.student_category == "none":
        # 沒有補貼身分＝補貼 0 元，與未提供相同；只有先前填過身分才需要清掉重算
        if profile.pop("student_category", None) is not None:
            applied.append("無補貼身分")
    elif extraction.student_category:
        label = CATEGORY_LABELS[extraction.student_category]
        set_profile("student_category", extraction.student_category, f"補貼身分 {label}")
    if extraction.is_taipei_registered is not None:
        yes = extraction.is_taipei_registered
        set_profile("is_taipei_registered", yes, "設籍台北市" if yes else "未設籍台北市")
    if extraction.is_self_reported_rooftop is not None:
        yes = extraction.is_self_reported_rooftop
        set_profile("is_self_reported_rooftop", yes, "頂樓加蓋" if yes else "非頂樓加蓋")
    if extraction.occupants is not None and extraction.occupants >= 1:
        set_profile("occupants", extraction.occupants, f"同住 {extraction.occupants} 人")
    if extraction.monthly_kwh is not None and extraction.monthly_kwh >= 0:
        set_profile("monthly_kwh", extraction.monthly_kwh, f"月用電 {extraction.monthly_kwh:g} 度")

    if applied and profile != (state.get("user_profile") or {}):
        updates["user_profile"] = profile
    return updates, applied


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
    lines = []
    if applied := state.get("chat_applied"):
        lines += [f"已依你補充的資訊重算：{'、'.join(applied)}", ""]
    lines += [
        "## 評估結果",
        f"- 判斷：**{(report.get('verdict') or {}).get('label', '無法判斷')}**",
    ]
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


def last_assistant_text(messages: list | None) -> str:
    """最近一則給人看的助理回覆（跳過報告彙整的 JSON 訊息）。"""
    for message in reversed(messages or []):
        if isinstance(message, AIMessage) and not is_json_message(message):
            return message_text(message)
    return ""


def make_extract_node(llm=None):
    """抽取節點：只判斷最後一則使用者訊息有沒有補資料（LLM 只抄寫，金額由程式解析）。

    沒有可套用的更新時改走追問。LLM 出錯時無法分辨是提問還是補資料，直接請使用者重傳：
    交給追問的話，模型可能聲稱「已更新」，但資料其實沒變。
    """

    def chat_extract(state: ChatState) -> dict:
        messages = state.get("messages") or []
        try:
            from app.agents.llm import get_llm

            # with_config 會與 langgraph 自己的 metadata 合併；原始 JSON 不該出現在聊天畫面
            extractor = (llm or get_llm()).with_structured_output(ChatExtraction)
            result = extractor.with_config(metadata=HIDDEN_FROM_CHAT).invoke(
                [
                    SystemMessage(EXTRACT_PROMPT.format(assistant=last_assistant_text(messages))),
                    HumanMessage(last_human_text(messages)),
                ]
            )
            if isinstance(result, dict):
                result = ChatExtraction.model_validate(result)
            if result is None:
                raise ValueError("模型沒有照結構化格式回答")
            updates, applied = extraction_updates(result, state)
        except Exception:  # 503、逾時、格式不符等
            logger.warning("抽取補充資料失敗", exc_info=True)
            return {
                "chat_applied": [],
                "chat_extract_failed": True,
                "messages": [AIMessage(content=EXTRACT_FAILED_REPLY)],
            }
        if not applied:
            return {"chat_applied": [], "chat_extract_failed": False}
        # rerun_count 設到上限：報告彙整不再 interrupt 或要求重跑，缺的項目直接列入待確認
        return {
            **updates,
            "chat_applied": applied,
            "chat_extract_failed": False,
            "rerun_count": MAX_RERUNS,
            "rerun_requests": [],
        }

    return chat_extract


# ---------- 多筆網址排行程 ----------

SCHEDULE_FAILED_TEXT = {
    "cancelled": "已取消這次看房規劃。想重排的話，再貼一次網址就可以。",
    "gave_up": "重新規劃超過 3 次仍沒有定案，請你直接決定要看哪幾間，或貼網址並換個條件重排。",
}


def candidate_from_listing(listing_id: str, parsed) -> dict:
    """591 擷取結果轉成候選物件；抓不到（parsed 為 None）就只留編號，交給行程管家查資料庫。"""
    candidate: dict = {"listing_id": listing_id}
    listing = getattr(parsed, "listing", None)
    if listing is not None:
        optional = {
            "address": listing.address,
            "asking_rent_ntd": listing.rent_ntd,
            "room_type": listing.room_type,
        }
        candidate.update({k: v for k, v in optional.items() if v})
    return candidate


def distinct_titles(candidates: list[dict]) -> None:
    """替候選物件取名：有地址用地址（同地址的加上物件編號區分），沒有就「591 物件 <id>」。"""
    counts: dict[str, int] = {}
    for c in candidates:
        if c.get("address"):
            counts[c["address"]] = counts.get(c["address"], 0) + 1
    for c in candidates:
        address = c.get("address")
        if not address:
            c["title"] = f"591 物件 {c['listing_id']}"
        elif counts[address] > 1:
            c["title"] = f"{address}（591 物件 {c['listing_id']}）"
        else:
            c["title"] = address


def make_schedule_prepare_node(listing_tools=None):
    """排行程的前置節點：抓每間 591 頁面（同時進行、個別失敗不影響其他間），組出 schedule_request。

    listing_tools：有 fetch_listing(url) 的物件（測試用替身）；None 時依 .env 選 MCP 或本機版。
    """

    def schedule_prepare(state: ChatState) -> dict:
        text = last_human_text(state.get("messages"))
        links = schedule_links(text)[:MAX_SCHEDULE_LISTINGS]
        tools = listing_tools
        if tools is None:
            from app.agents.dispatcher.tool_client import get_listing_tools

            tools = get_listing_tools()

        def fetch(link: dict):
            try:
                return tools.fetch_listing(link["url"])
            except Exception:  # ListingFetchError、NotImplementedError…：這間改由行程管家查資料庫
                logger.warning("抓取 591 物件 %s 失敗", link["id"], exc_info=True)
                return None

        with ThreadPoolExecutor(max_workers=MAX_FETCH_WORKERS) as pool:
            fetched = list(pool.map(fetch, links))
        candidates = [
            candidate_from_listing(x["id"], p) for x, p in zip(links, fetched, strict=True)
        ]
        distinct_titles(candidates)
        request: dict = {"candidates": candidates, "constraints": {}}
        remainder = URL_PATTERN.sub("", text).strip(" \t\r\n,，、;；")
        if re.search(r"\w", remainder):
            request["request_text"] = remainder
        return {"schedule_request": request}

    return schedule_prepare


def make_schedule_node(subgraph=None):
    """行程管家節點：把 schedule_request 交給行程管家，結果整理成 schedule_result。

    寫法同總控圖的 make_scheduler_node，但不加「本物件」候選（這裡沒有估價的物件）。
    subgraph 預設為 scheduler_graph；interrupt（need_info、confirm）由外層 checkpointer 處理。
    """

    def scheduler(state: ChatState, config) -> dict:
        request, errors = check_schedule_request(state.get("schedule_request"))
        if errors:
            return {"schedule_result": {"status": "invalid_request", "errors": errors}}
        result = (subgraph or scheduler_graph).invoke(request, config)
        constraints = result.get("constraints") or {}
        schedule_result = {
            "status": result.get("status"),
            "recommendation": result.get("recommendation"),
            "landlord_drafts": result.get("landlord_drafts") or [],
            "agent_messages": result.get("agent_messages") or [],
            "itinerary": result.get("itinerary") or [],
            "assumptions": result.get("assumptions") or [],
            "start": {
                "address": constraints.get("start_address"),
                "location": constraints.get("start_location"),
            },
            "date": constraints.get("date"),
            "mode": constraints.get("mode") or "transit",
        }
        if result.get("errors"):
            schedule_result["errors"] = result["errors"]
        return {"schedule_result": schedule_result}

    return scheduler


def needs_landlord_check(assumption: str) -> bool:
    """行程管家用「需向房東確認」標記先假設房東任何時間都可以看的物件。"""
    return "房東" in assumption and "確認" in assumption


def schedule_reply(state: ChatState) -> dict:
    """把行程結果整理成一則繁中 markdown 回覆（不用 LLM）。"""
    result = state.get("schedule_result") or {}
    status = result.get("status")
    titles = {
        c["listing_id"]: c.get("title") or c["listing_id"]
        for c in (state.get("schedule_request") or {}).get("candidates") or []
    }
    lines: list[str] = []
    if status == "done" and result.get("itinerary"):
        itinerary = result["itinerary"]
        start = result.get("start") or {}
        location = start.get("location")
        start_text = start.get("address") or (
            f"{location[0]:.5f}, {location[1]:.5f}" if location else "未提供"
        )
        lines += [
            "## 看房行程",
            f"- 日期：{result.get('date') or '尚未指定日期'}",
            f"- 出發地：{start_text}",
            "",
        ]
        days = sorted({item["day"] for item in itinerary})
        for day in days:
            if len(days) > 1:
                lines += [f"### 第 {day} 天"]
            stops = [i for i in itinerary if i["day"] == day]
            lines += [
                f"{n}. {i['start']}–{i['end']} {i['title']}" for n, i in enumerate(stops, start=1)
            ]
            lines.append("")
        scheduled = {i["listing_id"] for i in itinerary}
        left_out = [t for lid, t in titles.items() if lid not in scheduled]
        if left_out:
            lines += ["以下物件這次沒有排進行程：", *(f"- {t}" for t in left_out), ""]
        to_check = [a for a in result.get("assumptions") or [] if needs_landlord_check(a)]
        if to_check:
            lines += ["### 請向房東確認", *(f"- {a}" for a in to_check), ""]
        lines.append("想改日期、時間或出發地，請把網址連同新條件重新貼一次；也可以直接追問行程。")
    elif status == "invalid_request":
        lines += [
            "看房需求的格式有誤，所以沒有排行程：",
            *(f"- {e}" for e in result.get("errors") or []),
        ]
    else:
        lines.append(SCHEDULE_FAILED_TEXT.get(status, "這次沒有產生看房行程。"))
    if ignored := state.get("schedule_ignored_urls"):
        lines += [
            "",
            f"一次最多排 {MAX_SCHEDULE_LISTINGS} 間，以下 {len(ignored)} 個網址沒有納入：",
            *(f"- {u}" for u in ignored),
        ]
    return {"messages": [AIMessage(content="\n".join(lines).strip())]}


def build_chat_graph(
    checkpointer=None, supervisor=None, llm=None, maps=None, scheduler=None, listing_tools=None
):
    """supervisor：總控子圖；llm：抽取與追問用的模型；maps：重算財務時通勤地址轉座標用；
    scheduler：多筆網址排行程用的行程管家子圖；listing_tools：抓 591 頁面用的工具。

    以上測試可換成替身；None 時用預設。"""
    if supervisor is None:
        from app.agents.supervisor.graph import build_supervisor_graph

        supervisor = build_supervisor_graph()

    builder = StateGraph(ChatState)
    builder.add_node("chat_input", chat_input)
    builder.add_node("rashii", supervisor)
    builder.add_node("chat_reply", chat_reply)
    builder.add_node("chat_extract", make_extract_node(llm))
    builder.add_node("chat_followup", make_followup_node(llm))
    builder.add_node("finance", make_finance_node(partial(finance_node, maps=maps)))
    builder.add_node("report", reporter_node)
    builder.add_node("schedule_prepare", make_schedule_prepare_node(listing_tools))
    builder.add_node("scheduler", make_schedule_node(scheduler))
    builder.add_node("schedule_reply", schedule_reply)
    builder.add_edge(START, "chat_input")
    builder.add_conditional_edges(
        "chat_input",
        route_after_input,
        ["rashii", "chat_extract", "chat_followup", "schedule_prepare"],
    )
    builder.add_edge("schedule_prepare", "scheduler")
    builder.add_edge("scheduler", "schedule_reply")
    builder.add_edge("schedule_reply", END)
    builder.add_conditional_edges(
        "chat_extract", route_after_extract, ["finance", "chat_followup", END]
    )
    builder.add_edge("finance", "report")
    builder.add_edge("report", "chat_reply")
    builder.add_edge("rashii", "chat_reply")
    builder.add_edge("chat_reply", END)
    builder.add_edge("chat_followup", END)
    return builder.compile(checkpointer=checkpointer)
