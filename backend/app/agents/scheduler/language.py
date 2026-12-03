"""行程管家的語言理解：把使用者的需求描述、房東的回覆轉成結構化欄位。

原則：
  - 先用規則（快、免費、結果可預期），規則看不懂才交給 LLM
  - LLM 一律透過全組共用的 app.agents.llm.get_llm() 取得，換模型不需要改這裡
  - LLM 只負責「看懂文字」，輸出一律再用程式驗證（時間格式、日期、數值範圍），
    不合格的欄位直接丟掉；決策與計算仍由行程管家的程式完成
  - 沒有設定 LLM、網路錯誤、格式錯誤：一律當作「看不懂」，不讓整個流程失敗
"""

import re
from datetime import date, datetime, timedelta
from typing import Any, Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from app.agents.scheduler.time_parser import (
    PERIODS,
    RANGE_SEP_RE,
    TIME_RE,
    _to_minute,
    parse_availability,
)
from app.tools.route_solver import hhmm_to_minute, minute_to_hhmm

TAIPEI = ZoneInfo("Asia/Taipei")
MODES = ("transit", "driving", "walking", "bicycling")
WEEKDAYS = "一二三四五六日"


def _llm_structured(schema: type[BaseModel], prompt: str) -> BaseModel | None:
    """呼叫共用 LLM 取得結構化輸出；任何錯誤都回傳 None。"""
    from app.agents import llm  # 延後匯入：沒裝或沒設定模型時，規則仍可運作

    try:
        return llm.get_llm().with_structured_output(schema).invoke(prompt)
    except Exception:  # 沒設定模型、網路錯誤、格式錯誤都視為看不懂
        return None


def _valid_hhmm(value: str | None) -> str | None:
    if not value:
        return None
    try:
        return minute_to_hhmm(hhmm_to_minute(value))
    except (ValueError, AttributeError):
        return None


def _valid_date(value: str | None, today: date) -> str | None:
    """只接受今天起一年內的日期（YYYY-MM-DD）。"""
    if not value:
        return None
    try:
        day = date.fromisoformat(value)
    except ValueError:
        return None
    return day.isoformat() if today <= day <= today + timedelta(days=365) else None


# ---------- 使用者的需求描述 ----------


class RequestFields(BaseModel):
    """從使用者描述中抽出的條件；描述裡沒提到的一律填 null，不要猜。"""

    date: str | None = Field(None, description="看房日期 YYYY-MM-DD")
    available_from: str | None = Field(
        None, description="最早可以開始看房的時間 HH:MM（24 小時制）"
    )
    available_until: str | None = Field(None, description="最晚要結束的時間 HH:MM（24 小時制）")
    start_address: str | None = Field(None, description="出發地的地址或地標名稱")
    mode: Literal["transit", "driving", "walking", "bicycling"] | None = Field(
        None,
        description="主要交通方式：大眾運輸 transit、開車 driving、走路 walking、騎車 bicycling",
    )
    allow_taxi: bool | None = Field(None, description="是否願意搭計程車")
    allow_split_days: bool | None = Field(None, description="是否可以改天再看")
    hourly_wage_ntd: float | None = Field(None, description="時薪（元/小時）")
    must_see: list[str] = Field(
        default_factory=list, description="使用者說一定要看的物件名稱或編號"
    )


def _rule_request(text: str) -> dict[str, Any]:
    """不靠 LLM 也能抓到的部分：時段。"""
    t = text.strip().replace("：", ":")
    window = parse_availability(t)
    if not window or window["source"] == "anytime":
        return {}
    if not re.search(TIME_RE + RANGE_SEP_RE + TIME_RE, t):
        # 「五點前要結束」只說了結束時間、「兩點以後」只說了開始時間，另一端不要自己補
        if re.search(TIME_RE + r"\s*(以前|之前|前)", t):
            return {"available_until": window["end"]}
        if re.search(TIME_RE + r"\s*(以後|之後|後)", t):
            return {"available_from": window["start"]}
    return {"available_from": window["start"], "available_until": window["end"]}


def interpret_request(text: str, now: datetime | None = None) -> dict[str, Any]:
    """使用者的需求描述 → 條件欄位（只回傳看得懂且驗證過的欄位）。

    回傳 {"constraints": {...}, "must_see": [...], "source": "llm" | "rule" | "none"}
    """
    now = now or datetime.now(TAIPEI)
    today = now.date()
    weekday = WEEKDAYS[today.weekday()]
    parsed = _llm_structured(
        RequestFields,
        "以下是租屋者安排看房行程的需求描述，請抽出條件。只根據文字內容判斷，"
        "沒有提到的欄位填 null，不要猜。相對日期（例如「這週六」「明天」）請依今天換算。\n"
        f"今天是 {today.isoformat()}（星期{weekday}），時區為台北。\n"
        f"使用者的描述：{text}",
    )
    if parsed is None:
        rule = _rule_request(text)
        return {"constraints": rule, "must_see": [], "source": "rule" if rule else "none"}

    constraints: dict[str, Any] = {}
    if day := _valid_date(parsed.date, today):
        constraints["date"] = day
    start, end = _valid_hhmm(parsed.available_from), _valid_hhmm(parsed.available_until)
    if start and end and hhmm_to_minute(start) >= hhmm_to_minute(end):
        start = end = None  # 開始不早於結束，視為看錯
    if start:
        constraints["available_from"] = start
    if end:
        constraints["available_until"] = end
    if parsed.start_address and parsed.start_address.strip():
        constraints["start_address"] = parsed.start_address.strip()
    if parsed.mode in MODES:
        constraints["mode"] = parsed.mode
    for flag in ("allow_taxi", "allow_split_days"):
        if getattr(parsed, flag) is not None:
            constraints[flag] = bool(getattr(parsed, flag))
    if parsed.hourly_wage_ntd and 0 < parsed.hourly_wage_ntd <= 100_000:
        constraints["hourly_wage_ntd"] = float(parsed.hourly_wage_ntd)
    must_see = [m.strip() for m in parsed.must_see if m and m.strip()]
    return {"constraints": constraints, "must_see": must_see, "source": "llm"}


# ---------- 房東的回覆 ----------


class LandlordReply(BaseModel):
    """房東回覆的意思。"""

    kind: Literal["appointment", "window", "unavailable", "unknown"] = Field(
        description="appointment：約定或提議一個時間點；window：給一個可看時段；"
        "unavailable：當天不行；unknown：看不出來"
    )
    start: str | None = Field(None, description="時間點或時段開始 HH:MM（24 小時制）")
    end: str | None = Field(None, description="時段結束 HH:MM（24 小時制），時間點則填 null")


def _rule_reply(text: str) -> dict[str, Any] | None:
    t = text.strip().replace("：", ":")
    if re.search(r"(不行|不方便|沒辦法|無法|不可以|租出去|已出租)", t):
        # 「三點不行，四點可以」這類混合說法交給 LLM；完全沒提時間才判定為當天不行
        mentions_time = re.search(TIME_RE, t) or any(word in t for word in PERIODS)
        return None if mentions_time else {"unavailable": True}
    if re.search(TIME_RE + RANGE_SEP_RE + TIME_RE, t) or re.search(
        TIME_RE + r"\s*(以後|之後|後|以前|之前|前)", t
    ):
        window = parse_availability(t)
        return {"window": [window["start"], window["end"]], "appointment": None} if window else None
    times = list(re.finditer(TIME_RE, t))
    if len(times) == 1:  # 只提到一個時間點：「改三點半可以嗎」
        period, hour, colon_min, cn_min = times[0].groups()
        try:
            return {"appointment": minute_to_hhmm(_to_minute(period, hour, colon_min, cn_min))}
        except (ValueError, KeyError):
            return None
    window = parse_availability(t)
    if window:
        return {"window": [window["start"], window["end"]], "appointment": None}
    return None


def interpret_landlord_reply(text: str) -> dict[str, Any] | None:
    """房東的回覆 → 要更新到該物件的欄位；看不懂回傳 None。

    可能的結果：{"appointment": "15:30"}、{"window": ["15:00", "18:00"], "appointment": None}、
    {"unavailable": True}
    """
    if not text or not text.strip():
        return None
    rule = _rule_reply(text)
    if rule is not None:
        return rule
    parsed = _llm_structured(
        LandlordReply,
        "以下是房東對看房時間的回覆，請判斷他的意思。只根據文字內容判斷，看不出來就填 unknown，"
        f"不要猜。\n房東的回覆：{text}",
    )
    if parsed is None or parsed.kind == "unknown":
        return None
    if parsed.kind == "unavailable":
        return {"unavailable": True}
    start, end = _valid_hhmm(parsed.start), _valid_hhmm(parsed.end)
    if parsed.kind == "appointment" and start:
        return {"appointment": start}
    if parsed.kind == "window" and start and end and hhmm_to_minute(start) < hhmm_to_minute(end):
        return {"window": [start, end], "appointment": None}
    return None
