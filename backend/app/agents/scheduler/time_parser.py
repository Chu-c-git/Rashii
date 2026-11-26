"""把房東的口語時段（「週六下午都可以」「晚上七點以後」）轉成時間區間。

策略：先用規則解析常見說法（快、免費、結果可預期），規則看不懂時才交給 LLM，
LLM 也沒有設定或看不懂時，回傳 None，由行程管家改成「問使用者」。

規則的預設值（看房情境的慣例，屬於假設，會寫進 assumptions 讓使用者知道）：
  上午／早上 09:00–12:00、中午 12:00–14:00、下午 13:00–18:00、傍晚 17:00–19:00、晚上 18:00–21:00
  「X點以後」到 21:00 為止；「X點以前」從 09:00 開始
  沒寫上午／下午的 1~7 點，視為下午（很少人早上 1~7 點看房）
"""

import re
from typing import Literal, TypedDict

from app.tools.route_solver import hhmm_to_minute, minute_to_hhmm

DAY_START = 9 * 60
DAY_END = 21 * 60

PERIODS: dict[str, tuple[int, int]] = {
    "上午": (9 * 60, 12 * 60),
    "早上": (9 * 60, 12 * 60),
    "中午": (12 * 60, 14 * 60),
    "下午": (13 * 60, 18 * 60),
    "傍晚": (17 * 60, 19 * 60),
    "晚上": (18 * 60, 21 * 60),
}
ANYTIME_WORDS = ("整天", "都可以", "隨時", "看你方便", "你方便", "皆可", "都行")

CN_DIGITS = {"零": 0, "一": 1, "二": 2, "兩": 2, "三": 3, "四": 4, "五": 5}
CN_DIGITS |= {"六": 6, "七": 7, "八": 8, "九": 9}

PERIOD_RE = "(上午|早上|中午|下午|傍晚|晚上)"
HOUR_RE = r"(\d{1,2}|[零一二兩三四五六七八九十]{1,3})"
# 時間：「14:30」或「2點」「兩點半」「3點15分」
TIME_RE = rf"{PERIOD_RE}?\s*{HOUR_RE}\s*(?:[:：]\s*(\d{{2}})|[點点時]\s*(半|\d{{1,2}})?\s*分?)"
RANGE_SEP_RE = r"\s*(?:到|至|~|～|-|－|—)\s*"


class TimeWindow(TypedDict):
    start: str  # "HH:MM"
    end: str  # "HH:MM"
    source: Literal["rule", "llm", "anytime"]


def _cn_to_int(text: str) -> int:
    if text.isdigit():
        return int(text)
    if text == "十":
        return 10
    if text.startswith("十"):  # 十一、十二
        return 10 + CN_DIGITS[text[1]]
    if text.endswith("十"):  # 二十
        return CN_DIGITS[text[0]] * 10
    if "十" in text:  # 二十一
        tens, ones = text.split("十")
        return CN_DIGITS[tens] * 10 + CN_DIGITS[ones]
    return CN_DIGITS[text]


def _to_minute(
    period: str | None, hour_text: str, colon_min: str | None, cn_min: str | None
) -> int:
    hour = _cn_to_int(hour_text)
    if colon_min:
        minute = int(colon_min)
    elif cn_min == "半":
        minute = 30
    elif cn_min:
        minute = int(cn_min)
    else:
        minute = 0
    if period in ("下午", "傍晚", "晚上") and hour < 12:
        hour += 12
    elif period == "中午" and 1 <= hour <= 2:
        hour += 12
    elif period is None and 1 <= hour <= 7:
        hour += 12  # 沒寫上午／下午的 1~7 點，視為下午
    if not (0 <= hour <= 24 and 0 <= minute < 60):
        raise ValueError("時間不合理")
    return hour * 60 + minute


def _window(start: int, end: int, source: Literal["rule", "llm", "anytime"]) -> TimeWindow | None:
    if start >= end:
        return None
    return {"start": minute_to_hhmm(start), "end": minute_to_hhmm(end), "source": source}


def parse_availability(text: str) -> TimeWindow | None:
    """用規則解析房東的可看時段。看不懂回傳 None。"""
    t = text.strip().replace("：", ":")
    if not t:
        return None

    # 1. 明確的區間：「下午2點到5點」「14:00-17:30」
    m = re.search(TIME_RE + RANGE_SEP_RE + TIME_RE, t)
    if m:
        p1, h1, cm1, nm1, p2, h2, cm2, nm2 = m.groups()
        try:
            start = _to_minute(p1, h1, cm1, nm1)
            end = _to_minute(p2 or p1, h2, cm2, nm2)
        except (ValueError, KeyError):
            return None
        return _window(start, end, "rule")

    # 2. 「X點以後」「X點之前」
    m = re.search(TIME_RE + r"\s*(以後|之後|後|以前|之前|前)", t)
    if m:
        p, h, cm, nm, direction = m.groups()
        try:
            minute = _to_minute(p, h, cm, nm)
        except (ValueError, KeyError):
            return None
        if direction in ("以後", "之後", "後"):
            return _window(minute, DAY_END, "rule")
        return _window(DAY_START, minute, "rule")

    # 3. 只有時段詞：「週六下午都可以」
    for word, (start, end) in PERIODS.items():
        if word in t:
            return _window(start, end, "rule")

    # 4. 「整天都可以」「隨時」
    if any(word in t for word in ANYTIME_WORDS):
        return _window(DAY_START, DAY_END, "anytime")

    return None


def parse_with_llm(text: str) -> TimeWindow | None:
    """規則看不懂時才用 LLM 解析。沒有設定 GEMINI_MODEL 或解析失敗時回傳 None。"""
    from pydantic import BaseModel, Field

    from app.agents.llm import get_llm

    class LlmWindow(BaseModel):
        start: str | None = Field(description="開始時間 HH:MM（24 小時制），看不出來填 null")
        end: str | None = Field(description="結束時間 HH:MM（24 小時制），看不出來填 null")

    try:
        llm = get_llm().with_structured_output(LlmWindow)
        result = llm.invoke(
            "以下是房東回覆的可看房時間，請轉成當天的時間區間。"
            "只根據文字內容判斷，看不出明確時間就填 null，不要猜。\n"
            f"房東的回覆：{text}"
        )
    except Exception:  # 沒設定模型、網路錯誤、格式錯誤都視為看不懂
        return None
    if not result.start or not result.end:
        return None
    try:  # LLM 回傳的是 24 小時制，直接轉換，不套用「1~7 點視為下午」的規則
        start = hhmm_to_minute(result.start)
        end = hhmm_to_minute(result.end)
    except ValueError:
        return None
    return _window(start, end, "llm")
