"""行程管家的輸入檢查：先確認 candidates／constraints 的格式，格式錯的欄位不交給排程。

規則：
  - 「格式錯」（型別不對、時間不是 HH:MM、座標不是 [緯度, 經度]…）→ 列進 errors，不執行排程，
    由呼叫端把 errors 告訴使用者（依 state.py 約定寫成 status "invalid_request" 加上 errors）
  - 「缺資料」（沒給出發地、物件沒有位置…）不算錯，交給行程管家自己推估或停下來問使用者
"""

import re
from datetime import date
from typing import Any

from app.tools.route_solver import hhmm_to_minute, minute_to_hhmm

MODES = ("transit", "driving", "walking", "bicycling")
TEXT_FIELDS = ("title", "address", "room_type", "availability_text")
MONEY_FIELDS = ("asking_rent_ntd", "estimated_rent_ntd", "monthly_cost_ntd")
HHMM_RE = re.compile(r"^\d{1,2}:\d{2}$")


def _hhmm(value: Any, where: str, errors: list[str]) -> str | None:
    if isinstance(value, str) and HHMM_RE.match(value.strip()):
        try:
            return minute_to_hhmm(hhmm_to_minute(value.strip()))
        except ValueError:
            pass
    errors.append(f"{where}「{value}」不是 HH:MM 格式的時間（例如 14:00）")
    return None


def _point(value: Any, where: str, errors: list[str]) -> list[float] | None:
    ok = (
        isinstance(value, list | tuple)
        and len(value) == 2
        and all(isinstance(v, int | float) and not isinstance(v, bool) for v in value)
        and -90 <= value[0] <= 90
        and -180 <= value[1] <= 180
    )
    if ok:
        return [float(value[0]), float(value[1])]
    errors.append(f"{where}「{value}」要是 [緯度, 經度] 兩個數字，例如 [25.0, 121.55]")
    return None


def _positive(value: Any, where: str, errors: list[str]) -> float | None:
    if isinstance(value, int | float) and not isinstance(value, bool) and value > 0:
        return value
    errors.append(f"{where}「{value}」要是大於 0 的數字（不要加逗號或單位）")
    return None


def _flag(value: Any, where: str, errors: list[str]) -> bool | None:
    if isinstance(value, bool):
        return value
    errors.append(f"{where}「{value}」要是 true 或 false")
    return None


def _text(value: Any, where: str, errors: list[str]) -> str | None:
    if isinstance(value, str):
        return value.strip() or None
    errors.append(f"{where}「{value}」要是文字")
    return None


def _candidate(raw: Any, i: int, errors: list[str]) -> dict | None:
    where = f"候選物件第 {i + 1} 間"
    if not isinstance(raw, dict):
        errors.append(f"{where}要是物件資料（JSON 物件），收到的是「{raw}」")
        return None
    listing_id = raw.get("listing_id")
    if (
        isinstance(listing_id, bool)
        or not isinstance(listing_id, str | int)
        or not str(listing_id).strip()
    ):
        errors.append(f"{where}缺少 listing_id（物件編號或自訂代號）")
        return None
    out: dict = {**raw, "listing_id": str(listing_id).strip()}
    where = f"候選物件「{out['listing_id']}」的"
    checks = {
        "location": _point,
        "appointment": _hhmm,
        "must_see": _flag,
        **dict.fromkeys(MONEY_FIELDS, _positive),
        **dict.fromkeys(TEXT_FIELDS, _text),
    }
    for field, check in checks.items():
        if raw.get(field) is not None:
            out[field] = check(raw[field], f"{where} {field}", errors)
    window = raw.get("window")
    if window is not None:
        if isinstance(window, list | tuple) and len(window) == 2:
            start = _hhmm(window[0], f"{where} window 開始", errors)
            end = _hhmm(window[1], f"{where} window 結束", errors)
            if start and end and hhmm_to_minute(start) >= hhmm_to_minute(end):
                errors.append(f"{where} window 的開始 {start} 要早於結束 {end}")
            out["window"] = [start, end]
        else:
            example = '["13:00", "18:00"]'
            errors.append(f"{where} window「{window}」要是 [開始, 結束]，例如 {example}")
    return out


def _constraints(raw: Any, errors: list[str]) -> dict:
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        errors.append(f"constraints 要是條件資料（JSON 物件），收到的是「{raw}」")
        return {}
    out = dict(raw)
    if raw.get("start_location") is not None:
        out["start_location"] = _point(raw["start_location"], "出發地 start_location", errors)
    if raw.get("start_address") is not None:
        out["start_address"] = _text(raw["start_address"], "出發地址 start_address", errors)
    for field, name in (("available_from", "最早出發"), ("available_until", "最晚結束")):
        if raw.get(field) is not None:
            out[field] = _hhmm(raw[field], f"{name} {field}", errors)
    start, end = out.get("available_from"), out.get("available_until")
    if start and end and hhmm_to_minute(start) >= hhmm_to_minute(end):
        errors.append(f"可用時段的開始 {start} 要早於結束 {end}")
    if raw.get("date") is not None:
        try:
            out["date"] = date.fromisoformat(str(raw["date"])).isoformat()
        except ValueError:
            errors.append(f"看房日期 date「{raw['date']}」要是 YYYY-MM-DD 格式，例如 2026-12-12")
    if raw.get("mode") is not None and raw["mode"] not in MODES:
        errors.append(f"交通方式 mode「{raw['mode']}」只能是 {'、'.join(MODES)}")
    for field in ("allow_taxi", "allow_split_days"):
        if raw.get(field) is not None:
            out[field] = _flag(raw[field], field, errors)
    if raw.get("hourly_wage_ntd") is not None:
        out["hourly_wage_ntd"] = _positive(raw["hourly_wage_ntd"], "時薪 hourly_wage_ntd", errors)
    return out


def check_schedule_request(request: Any) -> tuple[dict, list[str]]:
    """檢查行程管家的輸入 {"candidates": [...], "constraints": {...}}。

    回傳 (整理後的輸入, errors)。errors 不是空的就代表格式不合法，不應執行排程。
    """
    errors: list[str] = []
    if request is None:
        return {"candidates": [], "constraints": {}}, errors
    if not isinstance(request, dict):
        return {}, [f"看房需求要是 JSON 物件（含 candidates、constraints），收到的是「{request}」"]
    raw_candidates = request.get("candidates")
    if raw_candidates is None:
        raw_candidates = []
    if not isinstance(raw_candidates, list):
        errors.append(f"candidates 要是物件清單（JSON 陣列），收到的是「{raw_candidates}」")
        raw_candidates = []
    candidates = [c for i, raw in enumerate(raw_candidates) if (c := _candidate(raw, i, errors))]
    ids = [c["listing_id"] for c in candidates]
    duplicated = sorted({i for i in ids if ids.count(i) > 1})
    if duplicated:
        errors.append(f"候選物件編號重複：{'、'.join(duplicated)}")
    cleaned = {
        **request,
        "candidates": candidates,
        "constraints": _constraints(request.get("constraints"), errors),
    }
    return cleaned, errors
