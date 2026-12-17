"""5. 行程管家 Agent 的各個節點（報告表 8、圖 9）。

流程（見 graph.py）：
  interpret（看懂文字描述）→ enrich（長期記憶、地址轉座標、查資料庫補齊）→ understand
         → (缺資料) ask_user → enrich（使用者補的地址也會換算）
             → plan → (排不進) negotiate ⇄ plan（與財務精算協商）
                    → recommend → confirm → finalize
                                        → (使用者改條件) understand（重新規劃，最多 3 次）

分工原則：
  - 所有計算（排程、車資、代價）都由程式完成：排程與交通時間透過共用 MCP server（rashii-tools）
  - 與財務精算 Agent 的協商在系統內部直接呼叫（finance_channel.py）；A2A 只用在整個系統的最外層
  - LLM 只在規則看不懂房東的口語時段時才使用（time_parser.parse_with_llm）
  - 改約訊息只產生草稿，由使用者確認後自行發送（報告第七節）
"""

from dataclasses import asdict
from datetime import date, datetime, timedelta

from langgraph.types import interrupt

from app.agents.scheduler.alternatives import (
    Stop,
    TripRequest,
    plan_trip,
    reschedule_sensitivity,
)
from app.agents.scheduler.finance_channel import FinanceReviewer, get_finance_reviewer
from app.agents.scheduler.language import interpret_landlord_reply, interpret_request
from app.agents.scheduler.memory import PreferenceMemory, get_preference_memory
from app.agents.scheduler.request_check import check_schedule_request
from app.agents.scheduler.state import AgentMessage, CandidateInput, SchedulerState, TraceStep
from app.agents.scheduler.time_parser import parse_availability, parse_with_llm
from app.agents.scheduler.tool_client import SchedulingTools, get_scheduling_tools
from app.data.repository import RentalRepository, RepositoryError, get_rental_repository
from app.tools.maps import GoogleMapsClient, MapsError, get_maps_client
from app.tools.route_solver import Visit, hhmm_to_minute, minute_to_hhmm
from app.tools.schedule_cost import DEFAULT_HOURLY_WAGE_NTD

MAX_REPLANS = 3  # 使用者改條件後重新規劃的上限（報告：重規劃 3 次仍無解就交由使用者決定）
MAX_NEGOTIATION_ROUNDS = 3  # 與財務精算協商的輪數上限
APPOINTMENT_TOLERANCE_MINUTES = 5  # 已約定時間容許晚到的分鐘數
SUGGESTION_STEP_MINUTES = 5  # 給房東的建議時間取整到 5 分鐘

# 看房停留時間（分鐘），依房型推估；假設值，會寫進 assumptions 告知使用者
DURATION_BY_ROOM_TYPE = {
    "套房": 15,
    "獨立套房": 15,
    "雅房": 15,
    "分租套房": 15,
    "整層住家": 30,
    "整層": 30,
}
DEFAULT_DURATION = 20

# 物件優先度：越高越不會被剔除
PRIORITY_MUST_SEE = 10  # 使用者標記必看
PRIORITY_GOOD_DEAL = 3  # 開價 ≤ 市場分析估價
PRIORITY_NORMAL = 2
PRIORITY_OVERPRICED = 1  # 開價高於估價 10% 以上
OVERPRICED_RATIO = 1.10

DEFAULT_DAY = ("13:00", "18:00")  # 使用者沒說時，以週末下午計（假設）

FIELD_NAMES = {
    "date": "日期",
    "available_from": "最早出發",
    "available_until": "最晚結束",
    "start_address": "出發地",
    "start_location": "出發地座標",
    "mode": "交通方式",
    "allow_taxi": "可搭計程車",
    "allow_split_days": "可改天再看",
    "hourly_wage_ntd": "時薪（元）",
}

KIND_NAMES = {
    "taxi": "搭計程車",
    "drop": "直接放棄",
    "reschedule": "請房東改約",
    "split_days": "改天再看",
}


# ---------- 小工具 ----------


def _step(node: str, stage: str, detail: str) -> list[TraceStep]:
    return [{"node": node, "stage": stage, "detail": detail}]


INTERNAL_IDS = {"this-listing"}  # 總控圖給「本次分析物件」的內部代號，不顯示給使用者


def _title(candidate: CandidateInput) -> str:
    if candidate.get("title"):
        return candidate["title"]
    if candidate["listing_id"] in INTERNAL_IDS:
        return candidate.get("address") or "本物件"
    return candidate["listing_id"]


def _priority(candidate: CandidateInput) -> tuple[int, str]:
    if candidate.get("must_see"):
        return PRIORITY_MUST_SEE, "使用者標記必看"
    asking, estimate = candidate.get("asking_rent_ntd"), candidate.get("estimated_rent_ntd")
    if asking and estimate:
        if asking > estimate * OVERPRICED_RATIO:
            return PRIORITY_OVERPRICED, f"開價 {asking:,} 元高於估價 {estimate:,} 元超過 10%"
        if asking <= estimate:
            return PRIORITY_GOOD_DEAL, f"開價 {asking:,} 元不高於估價 {estimate:,} 元"
    return PRIORITY_NORMAL, "一般"


def _departure_time(constraints: dict) -> str | None:
    """看房當天的出發時間（台北時間，RFC 3339），讓大眾運輸依實際班次估算；沒給日期回傳 None。"""
    day = constraints.get("date")
    if not day:
        return None
    start = minute_to_hhmm(hhmm_to_minute(constraints["available_from"]))
    return f"{day}T{start}:00+08:00"


def _merge_updates(candidates: list[CandidateInput], updates: dict) -> list[CandidateInput]:
    """把使用者補充的欄位合併進候選物件：updates = {listing_id: {欄位: 值}}。"""
    merged = []
    for candidate in candidates:
        patch = updates.get(candidate["listing_id"], {})
        merged.append({**candidate, **patch})
    return merged


def _dropped_ids(alternative: dict) -> list[str]:
    """某個方案最後「完全沒看到」的物件。"""
    if alternative["kind"] == "split_days":
        return list((alternative.get("second_day") or {}).get("conflicts", []))
    return list(alternative["schedule"]["conflicts"])


def _ask(
    questions: list[str],
    missing: list[dict],
    question: str,
    scope: str,
    field: str,
    candidate: CandidateInput | None = None,
) -> None:
    """加入一個問題，同時記下它對應的欄位（questions 與 missing 一一對應）。"""
    item: dict = {"scope": scope, "field": field, "question": question}
    if candidate is not None:
        item = {
            "scope": scope,
            "listing_id": candidate["listing_id"],
            "title": _title(candidate),
            "field": field,
            "question": question,
        }
    questions.append(question)
    missing.append(item)


# ---------- 節點 ----------


def _needs_lookup(candidate: CandidateInput) -> bool:
    wanted = ("location", "room_type", "asking_rent_ntd", "estimated_rent_ntd")
    return any(not candidate.get(field) for field in wanted)


def _geocode(maps: GoogleMapsClient | None, address: str, label: str, notes: list[str]):
    """地址轉座標；查不到或查詢失敗回傳 None（之後由 understand 問使用者）。"""
    if maps is None:
        notes.append(f"目前沒有設定地圖服務，無法換算{label}的地址「{address}」，請改提供座標。")
        return None
    try:
        point = maps.geocode(address)
    except MapsError:
        notes.append(f"地圖服務暫時無法查詢{label}的地址「{address}」。")
        return None
    if point is None:
        notes.append(f"找不到{label}的地址「{address}」，請確認地址是否正確。")
        return None
    notes.append(f"{label}的位置由地址「{address}」換算。")
    return [point[0], point[1]]


def _lookup_listing(
    repo: RentalRepository, candidate: CandidateInput, notes: list[str]
) -> CandidateInput:
    """從 591 物件資料與區域租金統計補齊欄位；已提供的值一律不覆寫。"""
    title = _title(candidate)
    updated = dict(candidate)
    try:
        info = repo.get_listing(candidate["listing_id"])
        filled = []
        if info:
            if not updated.get("location") and info.get("lat") is not None:
                updated["location"] = [info["lat"], info["lng"]]
                filled.append("位置")
            if not updated.get("room_type") and info.get("room_type"):
                updated["room_type"] = info["room_type"]
                filled.append(f"房型（{info['room_type']}）")
            if not updated.get("asking_rent_ntd") and info.get("rent_twd_per_month"):
                updated["asking_rent_ntd"] = round(info["rent_twd_per_month"])
                filled.append(f"開價（{updated['asking_rent_ntd']:,} 元/月）")
            if filled:
                notes.append(f"「{title}」的{'、'.join(filled)}取自 591 物件資料。")
            if info.get("status") and info["status"] != "active":
                status = info["status"]
                notes.append(f"「{title}」在 591 的最新狀態為「{status}」，可能已下架。")
        if (
            not updated.get("estimated_rent_ntd")
            and updated.get("location")
            and updated.get("room_type")
        ):
            lat, lng = updated["location"]
            area = repo.area_median_rent(lat, lng, updated["room_type"])
            if area:
                updated["estimated_rent_ntd"] = round(area["median_rent_twd_per_month"])
                unit = "所在六角網格" if area["level"] == "h3" else "所在里"
                notes.append(
                    f"「{title}」尚無市場分析估價，暫以{unit}{area['month'][:7]}"
                    f"同房型租金中位數 {updated['estimated_rent_ntd']:,} 元/月"
                    f"（{area['n']} 筆）判斷是否划算。"
                )
    except RepositoryError:
        notes.append(f"資料庫暫時無法查詢「{title}」，改用你提供的資料。")
    return updated


def validate_node(state: SchedulerState) -> dict:
    """先檢查輸入格式：格式錯的不硬排，直接告訴使用者哪個欄位錯；缺資料則留給後面處理。"""
    request, errors = check_schedule_request(
        {"candidates": state.get("candidates"), "constraints": state.get("constraints")}
    )
    if errors:
        return {
            "status": "invalid_request",
            "errors": errors,
            "trace": _step("validate", "感知", f"輸入格式有 {len(errors)} 處錯誤，請修正後再試。"),
        }
    return {"candidates": request["candidates"], "constraints": request["constraints"]}


def route_after_validate(state: SchedulerState) -> str:
    return "end" if state.get("status") == "invalid_request" else "interpret"


def interpret_node(state: SchedulerState) -> dict:
    """感知：使用者用文字描述需求時，先看懂再轉成條件。表單已填的欄位優先，不會被覆寫。"""
    text = (state.get("request_text") or "").strip()
    if not text or state.get("interpreted"):
        return {}
    result = interpret_request(text)
    constraints = dict(state.get("constraints") or {})
    picked = {k: v for k, v in result["constraints"].items() if k not in constraints}
    constraints.update(picked)

    candidates = list(state.get("candidates") or [])
    must_see = []
    for i, candidate in enumerate(candidates):
        names = {candidate["listing_id"], candidate.get("title") or ""} - {""}
        if any(
            m in names or (len(m) >= 2 and any(m in n for n in names)) for m in result["must_see"]
        ):
            candidates[i] = {**candidate, "must_see": True}
            must_see.append(_title(candidate))

    notes = []
    if picked:
        shown = "、".join(f"{FIELD_NAMES.get(k, k)} {v}" for k, v in picked.items())
        notes.append(f"從你的描述解讀出：{shown}。")
    if must_see:
        notes.append(f"你說一定要看：{'、'.join(must_see)}。")
    if result["source"] == "none":
        notes.append("看不懂你的文字描述，請改用欄位填寫條件。")
    detail = notes[0] if notes else "你的描述沒有新的條件，沿用表單內容。"
    return {
        "constraints": constraints,
        "candidates": candidates,
        "interpreted": True,
        "data_notes": notes,
        "trace": _step("interpret", "感知", detail),
    }


def enrich_node(
    state: SchedulerState,
    repo: RentalRepository | None = None,
    maps: GoogleMapsClient | None = None,
    memory: PreferenceMemory | None = None,
) -> dict:
    """感知：先自己補齊資料，補不到的才交給 understand 問使用者。

    - 長期記憶：沿用使用者上次自己提供的時薪、出發地、交通方式（這次沒填的才用）
    - 出發地與物件只有地址時：用 Google Geocoding 換算座標
    - 物件的位置、房型、開價：rental591 的物件資料（listing_id 為 591 物件編號）
    - 還沒有市場分析估價時：用所在六角網格（樣本不足時退到所在里）同房型的近期租金中位數暫代
    使用者或其他 Agent 已提供的欄位一律不覆寫。使用者補資料或改條件後會再執行一次。
    """
    repo = repo if repo is not None else get_rental_repository()
    maps = maps if maps is not None else get_maps_client()
    notes: list[str] = []
    result: dict = {}

    constraints = dict(state.get("constraints") or {})
    user_id = state.get("user_id")
    if user_id and not state.get("recalled"):  # 第一次執行時才讀記憶
        result["recalled"] = True
        memory = memory if memory is not None else get_preference_memory()
        remembered = {k: v for k, v in memory.get(user_id).items() if k not in constraints}
        if "start_location" in constraints or "start_address" in constraints:
            remembered.pop("start_location", None)
            remembered.pop("start_address", None)
        if remembered:
            constraints.update(remembered)
            result["constraints"] = constraints
            parts = [f"{FIELD_NAMES.get(k, k)} {v}" for k, v in remembered.items()]
            parts = [p for p, k in zip(parts, remembered, strict=True) if k != "start_location"]
            if "start_location" in remembered and "start_address" not in remembered:
                parts.append("出發地")
            notes.append(f"沿用你上次的設定：{'、'.join(parts)}。")

    if not constraints.get("start_location") and constraints.get("start_address"):
        point = _geocode(maps, constraints["start_address"], "出發地", notes)
        if point:
            constraints["start_location"] = point
            result["constraints"] = constraints

    candidates = state.get("candidates") or []
    enriched: list[CandidateInput] = []
    changed = False
    for candidate in candidates:
        updated = candidate
        if repo is not None and _needs_lookup(updated):
            updated = _lookup_listing(repo, updated, notes)
        if not updated.get("location") and updated.get("address"):
            point = _geocode(maps, updated["address"], f"「{_title(updated)}」", notes)
            if point:
                updated = {**updated, "location": point}
        changed = changed or updated is not candidate
        enriched.append(updated)
    if changed:
        result["candidates"] = enriched

    previous = state.get("data_notes") or []
    new_notes = [n for n in notes if n not in previous]
    result["data_notes"] = previous + new_notes
    detail = (
        f"自己補齊資料（{len(new_notes)} 項）：{new_notes[0]}"
        if new_notes
        else "資料已齊全，不需要另外查詢。"
    )
    result["trace"] = _step("enrich", "感知", detail)
    return result


def understand_node(state: SchedulerState) -> dict:
    """感知與檢查：解析時段、推估缺漏欄位、判斷模式 A/B；無法推估的才列成問題。"""
    constraints = dict(state.get("constraints") or {})
    assumptions: list[str] = list(state.get("data_notes") or [])
    questions: list[str] = []
    missing: list[dict] = []  # 與 questions 一一對應的結構化缺漏欄位，給前端畫表單
    defaulted = [k for k in ("mode", "allow_taxi", "allow_split_days") if k not in constraints]

    if not constraints.get("start_location"):
        _ask(questions, missing, "請提供出發地點（地址或座標）。", "constraints", "start_address")
    if not constraints.get("available_from") or not constraints.get("available_until"):
        constraints.setdefault("available_from", DEFAULT_DAY[0])
        constraints.setdefault("available_until", DEFAULT_DAY[1])
        assumptions.append(
            f"你沒有說當天可以看房的時間，先以 {constraints['available_from']}–"
            f"{constraints['available_until']} 計。"
        )
    if not constraints.get("hourly_wage_ntd"):
        defaulted.append("hourly_wage_ntd")
        constraints["hourly_wage_ntd"] = DEFAULT_HOURLY_WAGE_NTD
        assumptions.append(
            f"你沒有提供時薪，以 2026 年基本工資時薪 {DEFAULT_HOURLY_WAGE_NTD} 元換算時間成本。"
        )
    constraints.setdefault("mode", "transit")
    constraints.setdefault("allow_taxi", True)
    constraints.setdefault("allow_split_days", True)

    try:
        day_from = hhmm_to_minute(constraints["available_from"])
        day_until = hhmm_to_minute(constraints["available_until"])
    except ValueError:
        _ask(
            questions,
            missing,
            "你當天可以看房的時間格式看不懂，請用「13:00 到 18:00」這樣的格式。",
            "constraints",
            "available_time",
        )
        day_from, day_until = (hhmm_to_minute(t) for t in DEFAULT_DAY)

    visits: list[dict] = []
    all_appointed = True
    for candidate in state.get("candidates") or []:
        lid, title = candidate["listing_id"], _title(candidate)
        if candidate.get("unavailable"):
            assumptions.append(f"「{title}」的房東說當天不行，這次不排，可以考慮改天再看。")
            continue
        if not candidate.get("location"):
            _ask(
                questions,
                missing,
                f"請提供「{title}」的地址或座標。",
                "candidate",
                "address",
                candidate,
            )
            continue

        room_type = candidate.get("room_type")
        duration = DURATION_BY_ROOM_TYPE.get(room_type or "", DEFAULT_DURATION)
        if room_type not in DURATION_BY_ROOM_TYPE:
            assumptions.append(f"「{title}」房型不明，看房時間先抓 {DEFAULT_DURATION} 分鐘。")

        if candidate.get("appointment"):
            start = hhmm_to_minute(candidate["appointment"])
            earliest, latest = start, start + APPOINTMENT_TOLERANCE_MINUTES
        else:
            all_appointed = False
            window = candidate.get("window")
            text = candidate.get("availability_text")
            if not window and text:
                parsed = parse_availability(text) or parse_with_llm(text)
                if parsed is None:
                    _ask(
                        questions,
                        missing,
                        f"「{title}」的房東說「{text}」，我看不出確切時間，請問大概幾點到幾點？",
                        "candidate",
                        "window",
                        candidate,
                    )
                    continue
                window = [parsed["start"], parsed["end"]]
                assumptions.append(f"「{title}」房東說「{text}」，解讀為 {window[0]}–{window[1]}。")
            if not window:
                window = [minute_to_hhmm(day_from), minute_to_hhmm(day_until)]
                assumptions.append(
                    f"「{title}」還沒有房東的可看時段，先用你的可用時間排，需向房東確認。"
                )
            earliest, latest = hhmm_to_minute(window[0]), hhmm_to_minute(window[1])

        # 和使用者當天可用的時間取交集（看完要在 available_until 前結束）
        earliest, latest = max(earliest, day_from), min(latest, day_until - duration)
        if earliest > latest:
            assumptions.append(f"「{title}」的可看時段不在你當天可以看房的時間內，今天無法安排。")
            continue

        priority, reason = _priority(candidate)
        visits.append(
            {
                "listing_id": lid,
                "earliest": earliest,
                "latest": latest,
                "duration": duration,
                "priority": priority,
                "priority_reason": reason,
                "location": candidate["location"],
                "appointed": bool(candidate.get("appointment")),
            }
        )

    mode = "B" if visits and all_appointed else "A"
    if questions:
        detail = f"檢查資料：還缺 {len(questions)} 項無法自行推估，需要問你。"
    else:
        how = (
            "都已約好時間，檢查能不能全部趕上"
            if mode == "B"
            else "尚未約時間，依你的空檔反推建議時段"
        )
        detail = f"檢查資料：{len(visits)} 間可以排；{how}。"
    return {
        "constraints": constraints,
        "visits": visits,
        "assumptions": assumptions,
        "questions": questions,
        "missing": missing,
        "planning_mode": mode,
        "defaulted_fields": defaulted,
        "status": "need_info" if questions else "awaiting_confirmation",
        "trace": _step("understand", "感知", detail),
    }


def _apply_answer(state: SchedulerState, answer) -> tuple[dict, list[str]]:
    """把使用者的回答併進候選物件與條件，並檢查格式；回傳 (更新, 格式錯誤)。"""
    if not isinstance(answer, dict):
        return {}, ["回答要是 {candidates, constraints} 的資料，請重新填寫。"]
    patch, new_constraints = answer.get("candidates") or {}, answer.get("constraints") or {}
    if not isinstance(patch, dict) or not all(isinstance(v, dict) for v in patch.values()):
        return {}, ["candidates 要是 {物件編號: {欄位: 值}}，請重新填寫。"]
    if not isinstance(new_constraints, dict):
        return {}, ["constraints 要是 {欄位: 值}，請重新填寫。"]
    request, errors = check_schedule_request(
        {
            "candidates": _merge_updates(state.get("candidates") or [], patch),
            "constraints": {**(state.get("constraints") or {}), **new_constraints},
        }
    )
    if errors:
        return {}, errors
    return {"candidates": request["candidates"], "constraints": request["constraints"]}, []


def ask_user_node(state: SchedulerState) -> dict:
    """人機協作：資料不足時停下來問使用者（interrupt），補齊後重新檢查。

    恢復時傳入：{"candidates": {listing_id: {欄位: 值}}, "constraints": {欄位: 值}}
    表單填錯格式不會中斷執行：把錯誤放進 notice，同樣的問題再問一次。
    """
    payload = {
        "type": "need_info",
        "questions": state.get("questions", []),
        "missing": state.get("missing", []),
        "assumptions": state.get("assumptions", []),
    }
    while True:
        update, errors = _apply_answer(state, interrupt(payload))
        if not errors:
            return update
        payload = {**payload, "notice": "你填的內容格式不對：" + "；".join(errors)}


def plan_node(state: SchedulerState, tools: SchedulingTools | None = None) -> dict:
    """行動：透過排程工具（MCP）排程並試算替代方案。協商後受保護的物件，優先度提高到必看等級。"""
    constraints = state["constraints"]
    protected = set(state.get("protected") or [])
    stops = []
    for v in state.get("visits") or []:
        priority = v["priority"]
        if v["listing_id"] in protected:
            priority = max(priority, PRIORITY_MUST_SEE)
        visit = Visit(v["listing_id"], v["earliest"], v["latest"], v["duration"], priority)
        stops.append(Stop(visit, tuple(v["location"])))
    req = TripRequest(
        start=tuple(constraints["start_location"]),
        start_minute=hhmm_to_minute(constraints["available_from"]),
        day_end_minute=hhmm_to_minute(constraints["available_until"]),
        stops=stops,
        mode=constraints["mode"],
        hourly_wage_ntd=constraints["hourly_wage_ntd"],
        allow_taxi=constraints["allow_taxi"],
        allow_split_days=constraints["allow_split_days"],
        tools=tools or get_scheduling_tools(),
        departure_time=_departure_time(constraints),
        titles={c["listing_id"]: _title(c) for c in state.get("candidates") or []},
    )
    plan = plan_trip(req)
    base = plan.base
    conflict_names = "、".join(req.titles.get(x, x) for x in base.conflicts)
    if base.feasible:
        detail = (
            f"排出路線：{len(base.order)} 間全部排得進，交通共 {base.total_travel_minutes} 分鐘。"
        )
    elif plan.alternatives:
        best = plan.alternatives[0]
        detail = (
            f"{conflict_names} 排不進；試算 {len(plan.alternatives)} 個替代方案，"
            f"代價最低的是「{best.summary}」（約 {round(best.cost.total_ntd):,} 元）。"
        )
    else:
        detail = f"{conflict_names} 排不進，也找不到可行的替代方案。"
    return {
        "plan": asdict(plan),
        "sensitivity": reschedule_sensitivity(plan, req.hourly_wage_ntd),
        "trace": _step("plan", "規劃", detail),
    }


def negotiate_node(state: SchedulerState, finance: FinanceReviewer | None = None) -> dict:
    """MAS 協商：最佳方案要剔除物件時，先透過 A2A 徵詢財務精算 Agent；被反對就保護該物件並重排。"""
    alternatives = state["plan"]["alternatives"]
    protected = list(state.get("protected") or [])
    already_accepted = {
        m["content"].get("drop")
        for m in state.get("agent_messages") or []
        if m["sender"] == "finance" and m["performative"] == "accept"
    }
    best = alternatives[0]
    to_review = [
        lid for lid in _dropped_ids(best) if lid not in protected and lid not in already_accepted
    ]
    if not to_review:
        return {"negotiation_outcome": "none"}

    listing_id = to_review[0]
    titles = {c["listing_id"]: _title(c) for c in state.get("candidates") or []}
    name = titles.get(listing_id, listing_id)
    proposal: AgentMessage = {
        "sender": "scheduler",
        "receiver": "finance",
        "performative": "propose",
        "content": {
            "drop": listing_id,
            "alternative": best["kind"],
            "drop_cost_ntd": round(state["plan"]["listing_values_ntd"][listing_id]),
        },
        "reason": f"時段衝突，總代價最低的方案（{best['summary']}）需要放棄「{name}」。",
    }
    reply = (finance or get_finance_reviewer()).review(proposal, state.get("candidates") or [])
    rounds = state.get("negotiation_rounds", 0) + 1
    if reply["performative"] == "reject":
        protected.append(listing_id)
    verdict = "反對" if reply["performative"] == "reject" else "同意"
    detail = f"提議剔除「{name}」，徵詢財務精算 Agent → {verdict}：{reply['reason']}"
    if reply["performative"] == "reject":
        detail += f" 因此保留「{name}」，重新排程。"
    return {
        "agent_messages": [proposal, reply],
        "protected": protected,
        "negotiation_rounds": rounds,
        "negotiation_outcome": "rejected" if reply["performative"] == "reject" else "accepted",
        "trace": _step("negotiate", "協商", detail),
    }


def recommend_node(state: SchedulerState) -> dict:
    """反思與說明：選出推薦方案，說明取捨與不確定性，並擬好給房東的訊息草稿。"""
    plan = state["plan"]
    base, alternatives = plan["base"], plan["alternatives"]
    protected = set(state.get("protected") or [])
    titles = {c["listing_id"]: _title(c) for c in state.get("candidates") or []}
    lines: list[str] = []

    if base["feasible"]:
        chosen = {"kind": "base", "summary": "所有物件都排得進。", "schedule": base, "cost": None}
    else:
        lines.append(f"原本的安排排不進：{'、'.join(base['conflicts'])}。我試算了這些方案：")
        for alt in alternatives:
            lines.append(f"・{alt['summary']} 總代價約 {alt['cost']['total_ntd']} 元")
        acceptable = [a for a in alternatives if not set(_dropped_ids(a)) & protected]
        chosen = acceptable[0] if acceptable else alternatives[0]
        lines.append(f"推薦：{chosen['summary']}")

        for m in state.get("agent_messages") or []:
            if m["sender"] == "finance" and m["performative"] == "reject":
                lines.append(f"財務精算 Agent 反對剔除：{m['reason']}")
        if not acceptable and protected & set(_dropped_ids(chosen)):
            lines.append("時間上無論如何都排不進受保護的物件，建議改約或改天再看。")

        sens = state.get("sensitivity") or {}
        if sens and sens["optimistic"] != sens["pessimistic"]:
            if chosen["kind"] == sens["pessimistic"]:
                lines.append(
                    "提醒：推薦結果取決於房東願不願意改時間。"
                    f"如果你覺得房東很好商量，「{KIND_NAMES[sens['optimistic']]}」會更划算。"
                )
            else:
                lines.append(
                    "提醒：推薦結果取決於房東願不願意改時間。"
                    f"如果你覺得房東不好商量，建議改採「{KIND_NAMES[sens['pessimistic']]}」。"
                )

    drafts = _landlord_drafts(state, chosen, titles)
    recommendation = {
        "kind": chosen["kind"],
        "summary": chosen["summary"],
        "cost": chosen.get("cost"),
        "schedule": chosen["schedule"],
        "second_day": chosen.get("second_day"),
        "explanation": lines,
    }
    detail = f"推薦「{chosen['summary']}」"
    if chosen["kind"] != "base":
        detail += f"，因為在 {len(alternatives)} 個方案中總代價最低且不違反協商結果"
    return {
        "recommendation": recommendation,
        "landlord_drafts": drafts,
        "status": "awaiting_confirmation",
        "trace": _step(
            "recommend", "反思", detail + f"；並擬好 {len(drafts)} 則給房東的訊息草稿。"
        ),
    }


def _round_up(minute: int, latest: int, step: int = SUGGESTION_STEP_MINUTES) -> int:
    """建議時間往後取整到 5 分鐘（13:13 → 13:15），超過時段上限就維持原值。"""
    rounded = -(-minute // step) * step
    return rounded if rounded <= latest else minute


def _landlord_drafts(state: SchedulerState, chosen: dict, titles: dict[str, str]) -> list[dict]:
    """依推薦方案擬訊息草稿：還沒約的邀約、需要改時間的改約、改天看的詢問。"""
    visits = {v["listing_id"]: v for v in state.get("visits") or []}
    day_until = hhmm_to_minute(state["constraints"]["available_until"])
    suggestions = chosen.get("reschedule_suggestions") or {}
    drafts = []
    for lid, start in chosen["schedule"]["arrival"].items():
        visit, title = visits[lid], titles.get(lid, lid)
        if lid not in suggestions:  # 改約的時間已在 alternatives 取整並重新驗證過
            start = _round_up(start, visit["latest"])
        second_option = start + 30
        backup = (
            f"如果不方便，{minute_to_hhmm(second_option)} 也可以。"
            if second_option <= day_until - visit["duration"]
            else ""
        )
        if lid in suggestions and visit["appointed"]:
            text = (
                f"您好，我原本和您約看「{title}」，但當天行程有點衝突，"
                f"請問可以改到 {minute_to_hhmm(start)} 嗎？{backup}不好意思，謝謝您！"
            )
        elif not visit["appointed"]:
            text = (
                f"您好，我對您刊登的「{title}」很有興趣，想預約看房。"
                f"請問 {minute_to_hhmm(start)} 方便嗎？{backup}謝謝！"
            )
        else:
            continue
        drafts.append({"listing_id": lid, "text": text})
    for lid in (chosen.get("second_day") or {}).get("order", []):
        title = titles.get(lid, lid)
        drafts.append(
            {
                "listing_id": lid,
                "text": f"您好，我對「{title}」很有興趣，這次的時間剛好排不開，"
                "請問其他天同一個時段也可以看房嗎？謝謝！",
            }
        )
    return drafts


def confirm_node(state: SchedulerState) -> dict:
    """人機協作：呈現推薦與替代方案，等使用者決定（interrupt）。

    恢復時傳入其中一種：
      {"choice": "recommended" | "base" | "taxi" | "drop" | "reschedule" | "split_days"}
      {"updates": {listing_id: {欄位: 值}}}   ← 例如房東回覆了新時段，會重新規劃
      {"landlord_reply": {"listing_id": ..., "text": "改三點半可以嗎？"}}  ← 看懂後重新規劃
      {"cancel": True}
    """
    plan = state["plan"]
    constraints = state.get("constraints") or {}
    decision = interrupt(
        {
            "type": "confirm",
            "notice": state.get("reply_notice") or None,
            "recommendation": state["recommendation"],
            "route": _build_itinerary(
                state,
                state["recommendation"]["schedule"],
                state["recommendation"].get("second_day"),
            ),
            "alternatives": [
                {"kind": a["kind"], "summary": a["summary"], "total_ntd": a["cost"]["total_ntd"]}
                for a in plan["alternatives"]
            ],
            "landlord_drafts": state.get("landlord_drafts", []),
            "assumptions": state.get("assumptions", []),
            "agent_messages": state.get("agent_messages", []),
            # 地圖畫路線要用：出發點、日期與交通方式（形狀與聊天的 schedule_result 相同）
            "start": {
                "address": constraints.get("start_address"),
                "location": constraints.get("start_location"),
            },
            "date": constraints.get("date"),
            "mode": constraints.get("mode") or "transit",
        }
    )
    if decision.get("cancel"):
        return {
            "user_decision": decision,
            "status": "cancelled",
            "reply_notice": "",
            "trace": _step("confirm", "人機協作", "你取消了這次規劃。"),
        }
    understood = ""
    if "landlord_reply" in decision:
        reply = decision["landlord_reply"]
        lid, text = reply.get("listing_id"), reply.get("text", "")
        titles = {c["listing_id"]: _title(c) for c in state.get("candidates") or []}
        fields = interpret_landlord_reply(text) if lid in titles else None
        if fields is None:
            notice = (
                f"看不懂房東對「{titles.get(lid, lid)}」的回覆「{text}」，"
                "請直接填寫約定的時間，或換個說法再試一次。"
            )
            return {
                "user_decision": decision,
                "reply_notice": notice,
                "trace": _step("confirm", "感知", notice),
            }
        decision = {**decision, "updates": {lid: fields}}
        understood = f"房東對「{titles[lid]}」的回覆「{text}」解讀為：{_describe_update(fields)}。"
    if "updates" in decision:
        replans = state.get("replan_count", 0) + 1
        if replans > MAX_REPLANS:
            return {
                "user_decision": decision,
                "replan_count": replans,
                "status": "gave_up",
                "reply_notice": "",
                "trace": _step("confirm", "人機協作", "已重新規劃 3 次，交由你直接決定。"),
            }
        notes = list(state.get("data_notes") or [])
        if understood:
            notes.append(understood)
        return {
            "user_decision": decision,
            "candidates": _merge_updates(state.get("candidates") or [], decision["updates"]),
            "replan_count": replans,
            "protected": [],
            "negotiation_rounds": 0,
            "negotiation_outcome": "none",
            "reply_notice": "",
            "data_notes": notes,
            "trace": _step("confirm", "人機協作", understood or "條件有更新，重新規劃。"),
        }
    choice = decision.get("choice", "recommended")
    shown = "推薦方案" if choice == "recommended" else f"「{KIND_NAMES.get(choice, choice)}」"
    return {
        "user_decision": decision,
        "reply_notice": "",
        "trace": _step("confirm", "人機協作", f"你採用了{shown}。"),
    }


def _describe_update(fields: dict) -> str:
    if fields.get("unavailable"):
        return "當天不行"
    if fields.get("appointment"):
        return f"約在 {fields['appointment']}"
    start, end = fields["window"]
    return f"可看時段 {start}–{end}"


def _build_itinerary(state: SchedulerState, schedule: dict, second_day: dict | None) -> list[dict]:
    """把某個方案（第一天 + 第二天）轉成行程表：每站含時間、地址與座標。"""
    candidates = {c["listing_id"]: c for c in state.get("candidates") or []}
    visits = {v["listing_id"]: v for v in state.get("visits") or []}
    items = []
    for day, result in ((1, schedule), (2, second_day)):
        if not result:
            continue
        for lid in result["order"]:
            start = result["arrival"][lid]
            candidate = candidates.get(lid)
            lat, lng = visits[lid]["location"]
            items.append(
                {
                    "day": day,
                    "listing_id": lid,
                    "title": _title(candidate) if candidate else lid,
                    "address": (candidate or {}).get("address"),
                    "lat": float(lat),
                    "lng": float(lng),
                    "start": minute_to_hhmm(start),
                    "end": minute_to_hhmm(start + visits[lid]["duration"]),
                }
            )
    return items


def finalize_node(state: SchedulerState, memory: PreferenceMemory | None = None) -> dict:
    """輸出最終行程表與行事曆檔，並記住使用者這次自己提供的偏好（長期記憶）。"""
    choice = state.get("user_decision", {}).get("choice", "recommended")
    plan, rec = state["plan"], state["recommendation"]
    if choice in ("recommended", rec["kind"]):
        schedule, second_day = rec["schedule"], rec.get("second_day")
    elif choice == "base":
        schedule, second_day = plan["base"], None
    else:
        alt = next(a for a in plan["alternatives"] if a["kind"] == choice)
        schedule, second_day = alt["schedule"], alt.get("second_day")

    itinerary = _build_itinerary(state, schedule, second_day)
    viewing_date = state.get("constraints", {}).get("date")
    ics = to_ics(itinerary, viewing_date) if viewing_date else ""
    detail = f"產出行程表（{len(itinerary)} 站）" + ("與行事曆檔" if ics else "")
    user_id = state.get("user_id")
    if user_id:
        defaulted = set(state.get("defaulted_fields") or [])
        constraints = state.get("constraints") or {}
        prefs = {k: v for k, v in constraints.items() if k not in defaulted}
        (memory if memory is not None else get_preference_memory()).save(user_id, prefs)
        detail += "，並記住你這次提供的偏好，下次不用再填"
    return {
        "itinerary": itinerary,
        "ics": ics,
        "status": "done",
        "trace": _step("finalize", "行動", detail + "。"),
    }


def to_ics(itinerary: list[dict], viewing_date: str) -> str:
    """把第一天的行程轉成行事曆檔（.ics）。台北時間 UTC+8、無日光節約，直接換算成 UTC。"""
    day = date.fromisoformat(viewing_date)
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Rashii//Scheduler//ZH-TW"]
    for item in itinerary:
        if item["day"] != 1:
            continue
        start = datetime.combine(day, datetime.strptime(item["start"], "%H:%M").time())
        end = datetime.combine(day, datetime.strptime(item["end"], "%H:%M").time())
        utc = timedelta(hours=8)
        lines += [
            "BEGIN:VEVENT",
            f"UID:{viewing_date}-{item['listing_id']}@rashii",
            f"DTSTART:{(start - utc):%Y%m%dT%H%M%SZ}",
            f"DTEND:{(end - utc):%Y%m%dT%H%M%SZ}",
            f"SUMMARY:看房：{item['title']}",
            "END:VEVENT",
        ]
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"


# ---------- 條件邊 ----------


def route_after_understand(state: SchedulerState) -> str:
    return "ask_user" if state.get("questions") else "plan"


def route_after_plan(state: SchedulerState) -> str:
    return "recommend" if state["plan"]["base"]["feasible"] else "negotiate"


def route_after_negotiate(state: SchedulerState) -> str:
    """這一輪被反對且還沒超過協商上限 → 重排；同意了就再檢查下一個要剔除的物件；否則推薦。"""
    outcome = state.get("negotiation_outcome")
    if outcome == "none" or state.get("negotiation_rounds", 0) >= MAX_NEGOTIATION_ROUNDS:
        return "recommend"
    return "plan" if outcome == "rejected" else "negotiate"


def route_after_confirm(state: SchedulerState) -> str:
    status = state.get("status")
    if status in ("cancelled", "gave_up"):
        return "end"
    if state.get("reply_notice"):  # 看不懂房東的回覆：再問一次
        return "confirm"
    if "updates" in (state.get("user_decision") or {}):
        return "understand"
    return "finalize"
