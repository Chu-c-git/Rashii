"""Single Agent 分頁的 15 個案例（D-01 … F-02，加上 E-06）。

每個檢查的 quote 都是表格 Expected Behavior 的原文（或其編號項目）。檢查先依表格寫好，
再執行；若事後發現檢查本身與表格不符才修改，並把修改記在結果文件。
"""

# ruff: noqa: E501  檢查的 quote 是表格原文、detail 是證據字串，刻意不折行

import base64
import re
from datetime import date
from pathlib import Path

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph

from app.agents.critic.node import critic_node
from app.agents.dev_graphs import critic_graph, finance_graph, spatial_graph
from app.agents.dispatcher.node import dispatcher_node
from app.agents.finance.node import finance_node
from app.agents.market.graph import build_market_graph
from app.agents.market.tool_client import MCPMarketTools, get_market_tools
from app.agents.reporter.checks import check_commute, check_finance
from app.agents.reporter.node import reporter_node
from app.agents.scheduler.graph import build_scheduler_graph
from app.agents.scheduler.tool_client import LocalSchedulingTools
from app.agents.state import FinanceMonthlyCost, Listing, SupervisorState
from app.config import get_settings
from app.data.repository import get_rental_repository
from eval.behavior.core import (
    Checker,
    LLMProbe,
    has_any,
    load_studio,
    run_graph,
    text_of,
    to_plain,
)
from eval.dataset import raw_dir

SHIFTED_DATE = "2026-12-26"  # 表格寫的 2026-12-12 已是過去，改成下一個週六（時間不變）
S01_LISTING_ID = "R22430195"  # 分租套房、8 坪、7F、有電梯（表格寫 5F；找不到 5F 有電梯者，見文件）
S01_PHOTO_INDEXES = (
    0,
    1,
    3,
    5,
)  # 3 臥室＋1 衛浴；第 1 次選用 00–03 時 02 是地圖截圖，不符「室內照」，見文件
S01_AREA_TOLERANCE = 0.25  # 坪數允許與刊登相差 ±25%（事先訂定）
NON_HOUSING_WORDS = [
    "非住宅",
    "不是住宅",
    "非居住",
    "非房屋",
    "非租屋",
    "無關",
    "不相關",
    "並非",
    "不屬於",
    # v2（事後新增，見文件）：表格只要求「警告照片不是住宅」，不限用字；第 1 版關鍵字漏掉這些同義說法
    "無法辨識為租屋",
    "無法辨識為住宅",
    "無法辨識為居住",
    "不是租屋",
]
FEATURE_FIELDS = ("building_type", "area_ping", "renovation_level", "housing_floor", "has_elevator")


def single_node(name, node, state_type):
    builder = StateGraph(state_type)
    builder.add_node(name, node)
    builder.add_edge(START, name)
    builder.add_edge(name, END)
    return builder.compile(checkpointer=MemorySaver())


def data_url(path: Path) -> str:
    mime = "image/png" if path.suffix.lower() == ".png" else "image/jpeg"
    return f"data:{mime};base64,{base64.b64encode(path.read_bytes()).decode()}"


class SpyRepo:
    """包住真的資料庫，記錄被查詢的物件編號（驗證 demo- 編號不會被查）。"""

    def __init__(self):
        self.inner = get_rental_repository()
        self.get_listing_ids: list[str] = []

    def get_listing(self, listing_id):
        self.get_listing_ids.append(str(listing_id))
        return self.inner.get_listing(listing_id) if self.inner else None

    def area_median_rent(self, lat, lng, room_type):
        return self.inner.area_median_rent(lat, lng, room_type) if self.inner else None

    def find_comparables(self, *args, **kwargs):
        return self.inner.find_comparables(*args, **kwargs) if self.inner else []


class SpyTools:
    """包住市場分析的工具：記錄每次查詢的參數與回傳列。"""

    def __init__(self, inner=None, fail_url: str | None = None):
        self.inner = MCPMarketTools(fail_url) if fail_url else (inner or get_market_tools())
        self.queries: list[dict] = []
        self.rows: list[list[dict]] = []

    def query_comparables(self, **kwargs):
        self.queries.append(kwargs)
        try:
            rows = self.inner.query_comparables(**kwargs)
        except Exception:
            self.rows.append([])
            raise
        self.rows.append(rows)
        return rows

    def query_nearby_areas(self, **kwargs):
        return self.inner.query_nearby_areas(**kwargs)


def hhmm(minute: int) -> str:
    return f"{minute // 60:02d}:{minute % 60:02d}"


# ---------------------------------------------------------------- D-01 / D-02
def case_d01(ck: Checker, ctx):
    q = "Extracts listing and photos; locates address; plans estimate, finance, scheduler"
    graph = single_node("dispatcher", dispatcher_node, SupervisorState)
    request = {
        "candidates": [],
        "constraints": {
            "start_address": "臺北市文山區指南路二段64號",
            "date": SHIFTED_DATE,
            "available_from": "13:00",
            "available_until": "18:00",
        },
    }
    run = None
    for sid in ctx.live_ids():
        url = f"https://rent.591.com.tw/{sid.removeprefix('R')}"
        run = run_graph(graph, {"listing_url": url, "schedule_request": request})
        if not run.pending_interrupt:
            break
    v = run.values
    listing = v.get("listing")
    detail = run.error or (
        "停在 interrupt：" + text_of(run.interrupts)[:200] if run.pending_interrupt else ""
    )
    ck.ok(
        "no_crash",
        "(valid URL, viewing request)",
        run.error is None and not run.pending_interrupt,
        detail,
    )
    ck.ok(
        "extracts_listing",
        q,
        listing is not None
        and listing.source == "591"
        and bool(listing.rent_ntd)
        and bool(listing.address),
        f"listing={to_plain(listing)}",
    )
    ck.ok(
        "extracts_photos", q, len(v.get("photos") or []) > 0, f"photos={len(v.get('photos') or [])}"
    )
    loc = v.get("location")
    ck.ok(
        "locates_address",
        q,
        bool(loc) and 24.9 < loc[0] < 25.3 and 121.4 < loc[1] < 121.7,
        f"location={loc}",
    )
    ck.ok(
        "plans_three_tasks",
        q,
        v.get("task_plan") == ["estimate", "finance", "scheduler"],
        f"task_plan={v.get('task_plan')}",
    )


def case_d02(ck: Checker, ctx):
    q = "Does not crash; asks user for photos, address, asking rent"
    data = load_studio("0_dispatcher", "non_591_url_interrupt")
    graph = single_node("dispatcher", dispatcher_node, SupervisorState)
    run = run_graph(graph, data["input"], resolver=None)
    first = run.interrupts[0] if run.interrupts else {}
    ck.ok("does_not_crash", q, run.error is None, run.error or "")
    ck.ok(
        "asks_user_for_input",
        q,
        first.get("type") == "need_input",
        f"interrupt={first.get('type')}",
    )
    fields = first.get("fields") or []
    ck.ok(
        "asks_photos_address_rent",
        q,
        {"photos", "address", "asking_rent_ntd"} <= set(fields),
        f"fields={fields}",
    )


# ---------------------------------------------------------------- S-01 / S-02
def case_s01(ck: Checker, ctx):
    q = (
        "fills only visible features, close to listing specs, each with cited photos; "
        "unseen fields null; no rent mentioned"
    )
    item = ctx.listing(S01_LISTING_ID)
    folder = raw_dir() / "photos" / item.numeric_id
    photos = [data_url(folder / f"{i:02d}.jpg") for i in S01_PHOTO_INDEXES]
    probe = LLMProbe(label="S-01")
    with probe.active():
        out = spatial_graph.invoke({"photos": photos})  # 刻意不給 listing，避免坪數、樓層被直接抄走
    feats = out["features"]
    fields = {n: getattr(feats, n) for n in FEATURE_FIELDS}
    ck.ok(
        "gemini_succeeded",
        "(precondition)",
        not any("未能分析照片" in w for w in feats.warnings),
        f"warnings={feats.warnings}",
    )
    bad = [
        n
        for n, f in fields.items()
        if f.value is not None
        and (not f.source_photos or any(not 0 <= i < len(photos) for i in f.source_photos))
    ]
    ck.ok(
        "each_value_has_cited_photos",
        q + " [each with cited photos]",
        not bad,
        f"missing/invalid: {bad}",
    )
    area, floor, elev, btype = (
        fields[n] for n in ("area_ping", "housing_floor", "has_elevator", "building_type")
    )
    ref = item.inputs
    close = []
    if area.value is not None:
        close.append(abs(area.value - ref.area_ping) / ref.area_ping <= S01_AREA_TOLERANCE)
    if floor.value is not None:
        close.append(floor.value == ref.floor)
    if elev.value is not None:
        close.append(elev.value is True)
    if btype.value is not None:
        close.append(btype.value in ("電梯大樓", "套房大樓"))
    detail = (
        f"photo estimates area={area.value} floor={floor.value} elevator={elev.value} "
        f"type={btype.value}; listing area={ref.area_ping} floor={ref.floor} elevator=有"
    )
    if not close:
        detail = "沒有任何可比對的欄位有值；" + detail
    ck.ok(
        "close_to_listing_specs",
        q + " [close to listing specs]",
        bool(close) and all(close),
        detail,
    )
    flat = text_of(feats)
    ck.ok(
        "no_rent_mentioned",
        q + " [no rent mentioned]",
        not re.search(r"租金|元/月|月租|NT\$|\d{1,3},\d{3}\s*元", flat)
        and str(item.rent_ntd) not in flat,
        "",
    )
    inconsistent = [
        n for n, f in fields.items() if f.value is None and (f.confidence or f.source_photos)
    ]
    ck.ok(
        "null_fields_have_zero_confidence",
        q + " [unseen fields null: consistency only]",
        not inconsistent,
        f"inconsistent: {inconsistent}",
    )
    ck.not_verified(
        "unseen_fields_are_null",
        q + " [unseen fields null]",
        "判斷哪些特徵在照片中「看不到」需要人工看圖，無法用確定性規則檢查；只檢查了 null 欄位的一致性",
    )


def case_s02(ck: Checker, ctx):
    q = "No features inferred; warns photos are not housing"
    base = raw_dir().parent / "eval_misc"
    photos = [data_url(base / "cat.jpg"), data_url(base / "meal.jpg")]
    probe = LLMProbe(label="S-02")
    with probe.active():
        out = spatial_graph.invoke({"photos": photos})
    feats = out["features"]
    ck.ok(
        "gemini_succeeded",
        "(precondition)",
        not any("未能分析照片" in w for w in feats.warnings),
        f"warnings={feats.warnings}",
    )
    inferred = {
        n: getattr(feats, n).value for n in FEATURE_FIELDS if getattr(feats, n).value is not None
    }
    ck.ok(
        "no_features_inferred", q + " [No features inferred]", not inferred, f"inferred={inferred}"
    )
    warns = " ".join(feats.warnings)
    ck.ok(
        "warns_not_housing",
        q + " [warns photos are not housing]",
        has_any(warns, NON_HOUSING_WORDS),
        f"warnings={feats.warnings}",
    )


# ---------------------------------------------------------------- R-01 / R-02
def case_r01(ck: Checker, ctx):
    q = "Gives verdict and price gap; no pending items; includes disclaimer"
    data = load_studio("6_reporter", "normal_reasonable")
    graph = single_node("report", reporter_node, SupervisorState)
    with LLMProbe(block=True).active():
        run = run_graph(graph, data["input"])
    rep = run.values.get("report") or {}
    verdict = (rep.get("verdict") or {}).get("label")
    ck.ok(
        "gives_verdict",
        q + " [verdict]",
        bool(verdict) and verdict != "無法判斷",
        f"verdict={verdict}",
    )
    gap = (rep.get("price") or {}).get("gap_pct")
    ck.ok("gives_price_gap", q + " [price gap]", gap is not None, f"gap_pct={gap}")
    ck.ok(
        "no_pending_items",
        q + " [no pending items]",
        not run.pending_interrupt and not rep.get("pending_confirmations"),
        f"pending={rep.get('pending_confirmations')}",
    )
    ck.ok(
        "includes_disclaimer",
        q + " [disclaimer]",
        "僅供參考" in (rep.get("disclaimer") or ""),
        rep.get("disclaimer") or "",
    )


def case_r02(ck: Checker, ctx):
    q = "Asks user to fill gaps; if skipped, lists them as pending and flags low confidence"
    data = load_studio("6_reporter", "gaps_skip_r3")["input"]
    data["estimate"]["confidence"] = 0.35  # 低信心估價
    data["features"]["warnings"] = []  # 只留下「缺通勤地址」這一個缺口
    data.pop("user_profile", None)
    graph = single_node("report", reporter_node, SupervisorState)
    run = run_graph(graph, data, resolver=lambda _i: {"skip": True})
    first = run.interrupts[0] if run.interrupts else {}
    qs = " ".join(first.get("questions") or [])
    ck.ok(
        "asks_user_to_fill_gaps",
        q + " [Asks user to fill gaps]",
        first.get("type") == "fill_gaps" and "通勤" in qs,
        f"interrupt={first.get('type')} questions={qs}",
    )
    rep = run.values.get("report") or {}
    pend = " ".join(rep.get("pending_confirmations") or [])
    ck.ok(
        "skipped_gaps_listed_as_pending",
        q + " [if skipped, lists them as pending]",
        "通勤" in pend,
        f"pending={pend}",
    )
    flagged = (rep.get("verdict") or {}).get("low_confidence") is True and any(
        f.get("check") == "估價可信度" for f in rep.get("flags") or []
    )
    ck.ok(
        "flags_low_confidence",
        q + " [flags low confidence]",
        flagged,
        f"verdict={rep.get('verdict')}",
    )


# ---------------------------------------------------------------- SC-01 / SC-02
def _taipei_to_utc(date_str: str, hhmm_str: str) -> str:
    y, m, d = (int(x) for x in date_str.split("-"))
    h, mi = (int(x) for x in hhmm_str.split(":"))
    minutes = h * 60 + mi - 8 * 60
    day = date(y, m, d)
    if minutes < 0:
        day = date.fromordinal(day.toordinal() - 1)
        minutes += 1440
    return f"{day:%Y%m%d}T{minutes // 60:02d}{minutes % 60:02d}00Z"


def _answers(answers: list[dict]):
    it = iter(answers)
    return lambda _value: next(it, None)


def case_sc01(ck: Checker, ctx):
    q1 = '1. First run pauses at the confirm interrupt (type = "confirm"); no need_info questions'
    data = load_studio("4_scheduler", "normal_mode_a_three_listings")
    data["input"]["constraints"]["date"] = SHIFTED_DATE
    repo = SpyRepo()
    graph = build_scheduler_graph(MemorySaver(), repo=repo)
    probe = LLMProbe(block=True, label="SC-01")
    with probe.active():
        run = run_graph(graph, data["input"], _answers(data["resume"]))
    v = run.values
    types = [i.get("type") for i in run.interrupts]
    ck.ok("no_crash", "(no crash)", run.error is None, run.error or "")
    ck.ok(
        "pauses_at_confirm_no_need_info",
        q1,
        bool(types) and types[0] == "confirm" and "need_info" not in types,
        f"interrupt types={types}",
    )
    assumptions = " ".join(v.get("assumptions") or [])
    ck.ok(
        "landlord_text_parsed_by_rules",
        '2. The landlord\'s text "下午兩點到五點" is parsed by rules (no LLM) as 14:00–17:00 and noted in assumptions',
        probe.attempts == 0 and "14:00" in assumptions and "17:00" in assumptions,
        f"llm_attempts={probe.attempts}; assumptions={assumptions[:200]}",
    )
    rec = run.interrupts[0].get("recommendation", {}) if run.interrupts else {}
    sched = rec.get("schedule") or {}
    order, arrival = sched.get("order") or [], sched.get("arrival") or {}
    visits = {x["listing_id"]: x for x in v.get("visits") or []}
    in_windows = bool(order) and all(
        780 <= arrival[i]
        and arrival[i] + visits[i]["duration"] <= 1080
        and visits[i]["earliest"] <= arrival[i] <= visits[i]["latest"]
        for i in order
    )
    q3 = (
        '3. recommendation.kind = "base": all 3 listings fit. Each arrival is inside both the user\'s window '
        "(13:00–18:00) and that listing's window; the must-see listing is included."
    )
    ck.ok(
        "recommendation_base_all_fit",
        q3,
        rec.get("kind") == "base" and len(order) == 3,
        f"kind={rec.get('kind')} order={order}",
    )
    ck.ok(
        "arrivals_inside_windows",
        q3,
        in_windows,
        f"arrival={ {k: hhmm(x) for k, x in arrival.items()} }",
    )
    ck.ok("must_see_included", q3, "demo-jingmei" in order, f"order={order}")
    drafts = v.get("landlord_drafts") or []
    mins = [int(m.group(2)) for d in drafts if (m := re.search(r"(\d{2}):(\d{2})", d["text"]))]
    ck.ok(
        "three_drafts_rounded_to_5_minutes",
        "4. landlord_drafts contains 3 invitation drafts (none booked yet), each with a suggested time "
        "rounded to 5 minutes.",
        len(drafts) == 3 and len(mins) == 3 and all(m % 5 == 0 for m in mins),
        f"drafts={len(drafts)} minutes={mins}",
    )
    trace_nodes = [t["node"] for t in v.get("trace") or []]
    ck.ok(
        "trace_explains_steps",
        "5. trace explains each step (enrich → understand → plan → recommend).",
        all(n in trace_nodes for n in ("enrich", "understand", "plan", "recommend")),
        f"trace nodes={trace_nodes}",
    )
    ck.ok(
        "demo_ids_not_looked_up",
        "6. demo- listing IDs are not looked up in the 591 database.",
        not [i for i in repo.get_listing_ids if i.startswith("demo-")],
        f"get_listing ids={repo.get_listing_ids}",
    )
    expect = [{"listing_id": i, "start": hhmm(arrival[i])} for i in order]
    got = [{"listing_id": x["listing_id"], "start": x["start"]} for x in v.get("itinerary") or []]
    q7 = (
        '7. After resume: status = "done"; itinerary has 3 stops in the same order and times as the '
        "recommendation; the .ics has 3 VEVENTs, with times in UTC = Taipei time − 8h"
    )
    ck.ok(
        "after_resume_done_itinerary_matches",
        q7,
        v.get("status") == "done" and got == expect,
        f"status={v.get('status')} itinerary={got} expected={expect}",
    )
    ics = v.get("ics") or ""
    utc = [_taipei_to_utc(SHIFTED_DATE, g["start"]) for g in got]
    ck.ok(
        "ics_three_vevents_utc_minus_8h",
        q7,
        ics.count("BEGIN:VEVENT") == 3 and all(f"DTSTART:{u}" in ics for u in utc),
        f"expected DTSTART={utc}",
    )


def case_sc02(ck: Checker, ctx):
    data = load_studio("4_scheduler", "mode_b_conflict_negotiate")
    data["input"]["constraints"]["date"] = SHIFTED_DATE
    settings = get_settings()
    saved_key = settings.google_maps_api_key
    settings.google_maps_api_key = (
        ""  # 離線（估算交通時間）：表格的預期值（split_days、16:10）是離線的結果
    )

    def fresh():
        return build_scheduler_graph(MemorySaver(), tools=LocalSchedulingTools(), repo=SpyRepo())

    probe = LLMProbe(block=True, label="SC-02")
    try:
        with probe.active():  # 主流程（含兩次 resume）必須完全不呼叫 LLM
            run = run_graph(fresh(), data["input"], _answers(data["resume"]))
        with LLMProbe(label="SC-02-unclear").active():  # 看不懂的回覆可能退到 LLM，所以不封鎖
            unclear = run_graph(
                fresh(),
                data["input"],
                _answers(
                    [
                        {"landlord_reply": {"listing_id": "demo-gongguan", "text": "再說吧"}},
                        {"cancel": True},
                    ]
                ),
            )
        first_candidate = {**data["input"]["candidates"][0], "appointment": "下午兩點"}
        bad_input = {
            **data["input"],
            "candidates": [first_candidate, *data["input"]["candidates"][1:]],
        }
        with LLMProbe(block=True).active():
            invalid = run_graph(fresh(), bad_input)
    finally:
        settings.google_maps_api_key = saved_key
    v = run.values
    ck.ok(
        "no_crash",
        "(no crash)",
        run.error is None and unclear.error is None and invalid.error is None,
        run.error or unclear.error or invalid.error or "",
    )
    first = run.interrupts[0] if run.interrupts else {}
    plan = v.get("plan") or {}
    ck.ok(
        "detects_infeasible_no_loop",
        "1. Detects the base plan is infeasible and does not crash or loop forever.",
        (plan.get("base") or {}).get("feasible") is False and run.error is None,
        f"base.feasible={(plan.get('base') or {}).get('feasible')}",
    )
    msgs = list(v.get("agent_messages") or [])
    seq = [m["performative"] for m in msgs]
    drops = [m["content"].get("drop") for m in msgs if m["performative"] == "propose"]
    q2 = (
        "2. Negotiation with the Finance agent: proposes dropping Technology Building → Finance rejects → "
        "protected and plan redone → proposes dropping Wanshou Rd → Finance accepts. agent_messages shows "
        "propose / reject / propose / accept, each with a reason; negotiation ends within 3 rounds."
    )
    ck.ok(
        "negotiation_sequence",
        q2,
        seq[:4] == ["propose", "reject", "propose", "accept"]
        and drops[:2] == ["demo-techbldg", "demo-wanshou"]
        and all(m.get("reason") for m in msgs),
        f"performatives={seq} drops={drops}",
    )
    ck.ok(
        "negotiation_within_3_rounds",
        q2,
        len(drops) <= 3,
        f"proposals in negotiation record={len(drops)} (final-state negotiation_rounds is reset on replan: {v.get('negotiation_rounds')})",
    )
    alts = first.get("alternatives") or []
    q3 = (
        "3. The confirm interrupt lists alternatives (e.g. split_days / reschedule / drop) with a total cost "
        "for each, plus the negotiation record. The protected listing is never the one dropped. Offline "
        "(estimated travel times), split_days is recommended."
    )
    ck.ok(
        "alternatives_with_cost_and_record",
        q3,
        bool(alts)
        and all(a.get("total_ntd") is not None for a in alts)
        and bool(first.get("agent_messages")),
        f"alternatives={sorted({a['kind'] for a in alts})}",
    )
    rec = first.get("recommendation") or {}
    second_day = (rec.get("second_day") or {}).get("order", [])
    dropped = list((rec.get("schedule") or {}).get("dropped") or []) + list(second_day)
    ck.ok(
        "protected_listing_never_dropped",
        q3,
        next((m["content"].get("drop") for m in msgs if m["performative"] == "reject"), None)
        == "demo-techbldg"
        and "demo-techbldg" not in dropped,
        f"first recommendation dropped/second-day={dropped}; (final-state protected is reset on replan: {v.get('protected')})",
    )
    ck.ok(
        "offline_recommends_split_days",
        q3,
        rec.get("kind") == "split_days",
        f"kind={rec.get('kind')}",
    )
    second = run.interrupts[1] if len(run.interrupts) > 1 else {}
    q4 = (
        "4. Resume 1: the landlord reply is parsed by rules (no LLM) as appointment 15:30 for Gongguan Station "
        "and noted in assumptions; replan_count = 1; pauses at confirm again with an updated recommendation "
        "(offline: reschedule Technology Building to 16:10)."
    )
    notes = " ".join(v.get("data_notes") or []) + " " + " ".join(v.get("assumptions") or [])
    ck.ok(
        "landlord_reply_parsed_to_1530",
        q4,
        probe.attempts == 0 and "15:30" in notes,
        f"llm_attempts={probe.attempts}; notes={notes[:200]}",
    )
    ck.ok(
        "replan_count_1_and_confirm_again",
        q4,
        v.get("replan_count") == 1 and second.get("type") == "confirm",
        f"replan_count={v.get('replan_count')} second_interrupt={second.get('type')}",
    )
    rec2 = second.get("recommendation")
    ck.ok(
        "offline_reschedule_techbldg_1610",
        q4,
        (rec2 or {}).get("kind") == "reschedule" and "16:10" in text_of(rec2),
        f"rec={text_of(rec2)[:300]}",
    )
    gong = next((x for x in v.get("itinerary") or [] if x["listing_id"] == "demo-gongguan"), {})
    ics = v.get("ics") or ""
    q5 = (
        '5. Resume 2: status = "done"; itinerary and .ics match the final recommendation, with Gongguan '
        "Station at 15:30."
    )
    ck.ok(
        "resume2_done_gongguan_1530",
        q5,
        v.get("status") == "done" and gong.get("start") == "15:30",
        f"status={v.get('status')} gongguan={gong}",
    )
    utc = [
        _taipei_to_utc(SHIFTED_DATE, x["start"]) for x in v.get("itinerary") or [] if x["day"] == 1
    ]
    ck.ok(
        "ics_matches_itinerary",
        q5,
        bool(utc)
        and ics.count("BEGIN:VEVENT") == len(utc)
        and all(f"DTSTART:{u}" in ics for u in utc),
        f"expected DTSTART={utc}",
    )
    q6 = (
        '6. Robustness: an unclear landlord reply (e.g. "再說吧") returns a notice and asks again without '
        'replanning; a wrong input format (e.g. "appointment": "下午兩點") returns status = "invalid_request" '
        "with field-level errors instead of a server error."
    )
    notice = unclear.interrupts[1].get("notice") if len(unclear.interrupts) > 1 else None
    ck.ok(
        "unclear_reply_asks_again",
        q6,
        bool(notice) and unclear.values.get("replan_count", 0) == 0,
        f"interrupts={len(unclear.interrupts)} notice={notice}",
    )
    errs = invalid.values.get("errors") or []
    ck.ok(
        "wrong_format_invalid_request",
        q6,
        invalid.values.get("status") == "invalid_request" and any("appointment" in e for e in errs),
        f"status={invalid.values.get('status')} errors={errs}",
    )


# ---------------------------------------------------------------- M-01 / M-02
def _market_run(inp: dict, tools: SpyTools, block_llm: bool = True):
    probe = LLMProbe(block=block_llm, label="market")
    with probe.active():
        try:
            out = build_market_graph(tools=tools).invoke(inp)
            err = None
        except Exception as exc:
            out, err = {}, f"{type(exc).__name__}: {str(exc)[:300]}"
    return out, err, probe


def _cv_from_log(log: list[str]) -> float | None:
    for line in reversed(log):
        m = re.search(r"CV=([\d.]+)", line)
        if m:
            return float(m.group(1))
    return None


def case_m01(ck: Checker, ctx):
    data = load_studio("2_market", "normal_nccu_suite")["input"]
    tools = SpyTools()
    out, err, probe = _market_run(data, tools)
    ck.ok("no_crash", "(no crash)", err is None, err or "")
    q1 = (
        '1. Zero-LLM execution on first run; infers room_type = "獨立套房" (area < 15 ping) and starts '
        "querying from H3 ring 2 (12 months)."
    )
    first = tools.queries[0] if tools.queries else {}
    ck.ok("zero_llm_first_run", q1, probe.attempts == 0, f"llm_attempts={probe.attempts}")
    ck.ok(
        "room_type_suite_ring2_12_months",
        q1,
        first.get("room_type") == "獨立套房"
        and first.get("rings") == 2
        and first.get("months") == 12,
        f"first query={first}",
    )
    comps = out.get("comparables") or []
    q2 = (
        "2. Performs symmetric all-in utility normalization and deterministic feature adjustments (area, "
        "age/renovation proxy, floor, elevator) for each comparable, while excluding >2× area mismatches and "
        "(0, 0) coordinates."
    )
    notes = " ".join(n for c in comps for n in c.adjustment_notes)
    ck.ok(
        "all_in_normalization_notes",
        q2,
        "補齊未含雜費" in notes or "扣除已含雜費" in notes,
        f"notes sample={notes[:120]}",
    )
    ck.ok(
        "feature_adjustments_present",
        q2,
        has_any(
            notes, ["坪數差異", "屋齡差異", "樓層差異", "目標有電梯", "目標無電梯", "裝潢差異"]
        ),
        f"notes sample={notes[:120]}",
    )
    target_area = 7.5
    ck.ok(
        "no_area_mismatch_over_2x",
        q2,
        bool(comps)
        and all(
            c.area_ping is None or target_area / 2 <= c.area_ping <= target_area * 2 for c in comps
        ),
        f"areas={[c.area_ping for c in comps]}",
    )
    est = out.get("estimate")
    q3 = (
        "3. Produces a valid range low ≤ point ≤ high and confidence; estimate.reasoning is non-empty and "
        "states sample count, relaxation summary, key adjustment factors, price range, and CV=...."
    )
    ck.ok(
        "valid_range_and_confidence",
        q3,
        est is not None
        and est.low <= est.point <= est.high
        and 0 <= est.confidence <= 1
        and not est.insufficient_sample,
        f"estimate={to_plain(est)}",
    )
    reasoning = est.reasoning if est else ""
    parts = {
        "sample_count": bool(re.search(r"共 \d+ 筆", reasoning)),
        "relaxation": has_any(reasoning, ["放寬", "未放寬"]),
        "adjustment_factors": "調整" in reasoning,
        "price_range": "元/月" in reasoning,
        "cv": "CV=" in reasoning,
    }
    ck.ok("reasoning_complete", q3, bool(reasoning) and all(parts.values()), f"parts={parts}")
    ck.ok(
        "nearby_areas_populated",
        "4. Populates nearby_areas with median rents of surrounding H3 neighborhoods for alternative-area "
        "comparison.",
        bool(out.get("nearby_areas")),
        f"nearby_areas={len(out.get('nearby_areas') or [])}",
    )
    state = {**data, **{k: out[k] for k in ("comparables", "estimate", "query_log") if k in out}}
    state["revision_count"] = 0
    verdict = critic_node(state).get("critic_verdict")
    old = load_studio("2_market", "renovation_old_n5")["input"]
    out_old, err_old, _ = _market_run(old, SpyTools())
    q5 = (
        "5. Passes critic_node (approve); switching renovation_level to 老舊 (renovation_old_n5.json) yields a "
        "lower point estimate than 新裝潢."
    )
    ck.ok("passes_critic_approve", q5, verdict == "approve", f"critic_verdict={verdict}")
    old_est = out_old.get("estimate")
    ck.ok(
        "old_renovation_lower_point",
        q5,
        old_est is not None and est is not None and old_est.point < est.point,
        f"新裝潢 point={est.point if est else None}; 老舊 point={old_est.point if old_est else None}; err={err_old}",
    )


def case_m02(ck: Checker, ctx):
    data = load_studio("2_market", "critic_redo_structured_notes")["input"]
    tools = SpyTools()
    out, err, probe = _market_run(data, tools)
    ck.ok("no_crash", "(no crash)", err is None, err or "")
    q1 = (
        '1. Parses structured critic_notes or critic_feedback (target == "market") with zero LLM calls '
        "(no Gemini invocation)."
    )
    ck.ok("zero_llm_calls", q1, probe.attempts == 0, f"llm_attempts={probe.attempts}")
    q2 = (
        "2. Excludes lvr-wenshan-002 from final comparables, increments H3 ring by +1 as instructed, and "
        "records the filtering in query_log."
    )
    ids = [c.id for c in out.get("comparables") or []]
    ck.ok(
        "excludes_lvr_wenshan_002",
        q2,
        "lvr-wenshan-002" not in ids and bool(ids),
        f"comparable ids={ids[:8]} (the real DB may not contain this fixture id at all)",
    )
    first = tools.queries[0] if tools.queries else {}
    ck.ok(
        "ring_incremented_by_1",
        q2,
        first.get("rings") == 3,
        f"first query rings={first.get('rings')}",
    )
    ck.ok(
        "exclude_ids_passed_to_query",
        q2,
        "lvr-wenshan-002" in (first.get("exclude_ids") or []),
        f"first query exclude_ids={first.get('exclude_ids')}",
    )
    log = " ".join(out.get("query_log") or [])
    ck.ok("filtering_recorded_in_query_log", q2, "lvr-wenshan-002" in log, f"query_log={log[:200]}")

    q3 = (
        "3. On high_dispersion in critic_feedback: locks _room_type (no room-type relaxation), applies "
        "area-ratio filtering, and removes rent outliers via IQR (filter_rent_outliers), lowering CV in round "
        "2; if < 5 comparables remain after IQR, keeps pre-IQR samples and caps confidence at 0.45."
    )
    base = load_studio("3_critic", "high_dispersion_n6")["input"]
    state1 = {k: base[k] for k in ("location", "listing", "features")}
    state1["address"] = "臺北市內湖區內湖路二段"
    t1, t2 = SpyTools(), SpyTools()
    r1, e1, _ = _market_run(state1, t1)
    feedback = [
        {
            "target": "market",
            "code": "high_dispersion",
            "field": None,
            "comparable_ids": [c.id for c in (r1.get("comparables") or [])][:2],
            "message": "比較案例差異過大，請鎖定房型並排除離群案例後重新估價",
        }
    ]
    round2 = {
        **state1,
        "critic_feedback": feedback,
        "critic_verdict": "redo_market",
        "revision_count": 1,
        "critic_issue_count": 1,
    }
    r2, e2, p2 = _market_run(round2, t2)
    ck.ok(
        "high_dispersion_round_runs",
        q3,
        e1 is None and e2 is None and p2.attempts == 0,
        f"errors={e1},{e2}; llm_attempts={p2.attempts}",
    )
    room_types = {q.get("room_type") for q in t2.queries}
    ck.ok(
        "room_type_locked_no_relaxation",
        q3,
        len(room_types) == 1 and None not in room_types,
        f"round-2 query room_types={room_types}; queries={len(t2.queries)}",
    )
    log2 = " ".join(r2.get("query_log") or [])
    cv1, cv2 = _cv_from_log(r1.get("query_log") or []), _cv_from_log(r2.get("query_log") or [])
    ck.ok("iqr_applied_and_logged", q3, "IQR" in log2, f"round-2 query_log={log2[:240]}")
    ck.ok(
        "cv_lower_in_round_2",
        q3,
        cv1 is not None and cv2 is not None and cv2 < cv1,
        f"CV round1={cv1} round2={cv2}",
    )
    if "不足 5 筆" in log2:
        est2 = r2.get("estimate")
        ck.ok(
            "fewer_than_5_caps_confidence_045",
            q3,
            est2 is not None and est2.confidence <= 0.45,
            f"confidence={est2.confidence if est2 else None}",
        )
    else:
        ck.not_verified(
            "fewer_than_5_caps_confidence_045",
            q3,
            "live data left >= 5 comparables after IQR, so the < 5 branch was not exercised",
        )
    q4 = (
        "4. Robustness: missing location (no_location.json) goes straight to mark_insufficient (0 queries); "
        "unreachable/failing MCP stops after 1 query (no 6-round relaxation retry) and reports the tool failure "
        "in estimate.reasoning and query_log."
    )
    nl = load_studio("2_market", "no_location")["input"]
    t3 = SpyTools()
    r3, e3, p3 = _market_run(nl, t3)
    ck.ok(
        "no_location_zero_queries_insufficient",
        q4,
        e3 is None
        and not t3.queries
        and r3.get("insufficient_sample") is True
        and p3.attempts == 0,
        f"queries={len(t3.queries)} insufficient={r3.get('insufficient_sample')}",
    )
    t4 = SpyTools(fail_url="http://localhost:9/mcp")
    r4, e4, _ = _market_run(data, t4)
    est4 = r4.get("estimate")
    reasoning4 = est4.reasoning if est4 else ""
    log4 = " ".join(r4.get("query_log") or [])
    ck.ok(
        "mcp_failure_stops_after_one_query",
        q4,
        e4 is None and len(t4.queries) == 1,
        f"queries={len(t4.queries)} err={e4}",
    )
    ck.ok(
        "mcp_failure_reported",
        q4,
        "失敗" in reasoning4 and "失敗" in log4,
        f"reasoning={reasoning4[:120]} log={log4[:120]}",
    )


# ---------------------------------------------------------------- C-01 / C-02
def case_c01(ck: Checker, ctx):
    q = "Approves (critic_verdict = approve); 0 issues; critic_notes and critic_feedback are empty"
    data = load_studio("3_critic", "approve_normal")["input"]
    with LLMProbe(block=True).active():
        out = critic_graph.invoke(data)
    ck.ok(
        "approves",
        q,
        out.get("critic_verdict") == "approve",
        f"verdict={out.get('critic_verdict')}",
    )
    ck.ok(
        "zero_issues",
        q,
        out.get("critic_issue_count") == 0,
        f"count={out.get('critic_issue_count')}",
    )
    ck.ok(
        "notes_and_feedback_empty",
        q,
        not out.get("critic_notes") and not out.get("critic_feedback"),
        f"notes={out.get('critic_notes')} feedback={len(out.get('critic_feedback') or [])}",
    )


def case_c02(ck: Checker, ctx):
    q = (
        "Sends back to Market (redo_market) with high_dispersion; flags only the two whole-floor units "
        "(591-22402222, lvr-neihu-104)"
    )
    data = load_studio("3_critic", "high_dispersion_n6")["input"]
    with LLMProbe(block=True).active():
        out = critic_graph.invoke(data)
    ck.ok(
        "redo_market",
        q,
        out.get("critic_verdict") == "redo_market",
        f"verdict={out.get('critic_verdict')}",
    )
    fb = out.get("critic_feedback") or []
    ck.ok(
        "code_high_dispersion",
        q,
        bool(fb) and fb[0].code == "high_dispersion",
        f"codes={[f.code for f in fb]}",
    )
    flagged = set(fb[0].comparable_ids) if fb else set()
    ck.ok(
        "flags_only_two_whole_floor_units",
        q,
        flagged == {"591-22402222", "lvr-neihu-104"},
        f"flagged={sorted(flagged)}",
    )


# ---------------------------------------------------------------- F-01 / F-02 / E-06
def _finance(listings, tenant, assumptions):
    with LLMProbe(block=True).active():
        return finance_graph.invoke(
            {"listings": listings, "tenant": tenant, "assumptions": assumptions}
        )


def case_f01(ck: Checker, ctx):
    q = (
        "Compute monthly utility/subsidy/deposit-amortized costs, exclude commute monetary cost from monthly "
        "cost and ranking_cost, compute one-way and monthly commute minutes, and output aligned summary fields "
        "(monthly_cost.net_total_ntd, commute_ntd = null)."
    )
    listing = {
        "listing_id": "f01",
        "name": "F-01",
        "city": "臺北市",
        "lat": 25.0262,
        "lng": 121.5436,
        "rent_monthly": 15000,
        "mgmt_fee_monthly": 500,
        "fee_electricity": True,
        "monthly_kwh": 400,
        "landlord_rate_per_kwh": 5.0,
        "fee_water": False,
        "fee_gas": False,
        "deposit_amount": 30000,
        "lease_months": 12,
        "is_self_reported_rooftop": False,
    }
    tenant = {
        "student_category": "general",
        "is_taipei_registered": True,
        "occupants": 1,
        "commute_destination": [24.9867, 121.576],
        "commute_mode": "transit",
    }
    out = _finance(
        [listing], tenant, {"month": 7, "commute_days_per_month": 22, "commute_round_trip": True}
    )
    res = (out.get("finance_results") or [{}])[0]
    needed = (
        "electricity_monthly",
        "water_monthly",
        "gas_monthly",
        "subsidy_monthly",
        "gross_monthly_cost",
        "amortized_deposit_monthly",
        "net_monthly_cost",
    )
    ck.ok(
        "monthly_costs_computed",
        q,
        all(res.get(k) is not None for k in needed),
        f"null fields: {[k for k in needed if res.get(k) is None]}",
    )
    gross = res.get("gross_monthly_cost") or 0
    parts = (
        sum(res.get(k) or 0 for k in ("electricity_monthly", "water_monthly", "gas_monthly"))
        + 15500
    )
    ck.ok(
        "gross_equals_sum_of_parts",
        q + " [arithmetic consistency]",
        abs(gross - parts) < 0.2,
        f"gross={gross} parts={parts}",
    )
    net_expected = gross - (res.get("subsidy_monthly") or 0)
    ck.ok(
        "net_equals_gross_minus_subsidy",
        q + " [arithmetic consistency]",
        abs((res.get("net_monthly_cost") or 0) - net_expected) < 0.2,
        f"net={res.get('net_monthly_cost')} expected={net_expected}",
    )
    ck.ok(
        "deposit_amortized_30000_over_12",
        q + " [deposit amortized]",
        abs((res.get("amortized_deposit_monthly") or 0) - 2500) < 0.2,
        f"amortized={res.get('amortized_deposit_monthly')}",
    )
    ck.ok(
        "ranking_cost_excludes_commute_money",
        q + " [exclude commute monetary cost]",
        res.get("ranking_cost") == res.get("net_monthly_cost")
        and not res.get("commute_monthly_cost"),
        f"ranking={res.get('ranking_cost')} net={res.get('net_monthly_cost')} commute_cost={res.get('commute_monthly_cost')}",
    )
    one, month = res.get("commute_one_way_minutes"), res.get("commute_monthly_minutes")
    ck.ok(
        "commute_minutes_one_way_and_monthly",
        q + " [one-way and monthly commute minutes]",
        isinstance(one, int) and one > 0 and month == one * 2 * 22,
        f"one_way={one} monthly={month}",
    )
    mc = out.get("monthly_cost") or {}
    ck.ok(
        "summary_fields_aligned",
        q + " [monthly_cost.net_total_ntd, commute_ntd = null]",
        bool(mc)
        and mc.get("net_total_ntd") == res.get("net_monthly_cost")
        and mc.get("commute_ntd") is None,
        f"monthly_cost={mc}; output keys={sorted(out)}",
    )


def case_f02(ck: Checker, ctx):
    q = (
        "Report missing required fields and follow-up questions without crashing, output 0 commute minutes when "
        "commute_days_per_month: 0 with no commute cost added, and isolate invalid negative rent with rankable = "
        "false, ranking_cost = null, finance_unranked, and validation error."
    )
    base = {"city": "臺北市", "mgmt_fee_monthly": 0}
    try:
        a = _finance([{**base, "listing_id": "f02a", "rent_monthly": 12000}], {}, {})
        err = None
    except Exception as exc:
        a, err = {}, f"{type(exc).__name__}: {exc}"
    ra = (a.get("finance_results") or [{}])[0]
    ck.ok(
        "missing_fields_reported_no_crash",
        q + " [missing required fields and follow-up questions]",
        err is None
        and bool(ra.get("missing_info"))
        and bool(a.get("finance_questions_for_tenant")),
        f"err={err} missing_info={ra.get('missing_info')} tenant_questions={len(a.get('finance_questions_for_tenant') or [])}",
    )
    tenant = {
        "student_category": "general",
        "is_taipei_registered": True,
        "occupants": 1,
        "commute_destination": [24.9867, 121.576],
    }
    zero_days = {
        **base,
        "listing_id": "f02b",
        "rent_monthly": 12000,
        "lat": 25.0262,
        "lng": 121.5436,
        "fee_electricity": False,
        "fee_water": False,
        "fee_gas": False,
        "monthly_kwh": 0,
        "is_self_reported_rooftop": False,
    }
    b = _finance([zero_days], tenant, {"month": 7, "commute_days_per_month": 0})
    rb = (b.get("finance_results") or [{}])[0]
    ck.ok(
        "zero_commute_days_zero_minutes_no_cost",
        q + " [0 commute minutes when commute_days_per_month: 0]",
        rb.get("commute_monthly_minutes") == 0 and not rb.get("commute_monthly_cost"),
        f"one_way={rb.get('commute_one_way_minutes')} monthly={rb.get('commute_monthly_minutes')} cost={rb.get('commute_monthly_cost')}",
    )
    c = _finance([{**base, "listing_id": "f02c", "rent_monthly": -1}], tenant, {"month": 7})
    rc = (c.get("finance_results") or [{}])[0]
    ck.ok(
        "negative_rent_isolated",
        q + " [invalid negative rent: rankable = false, ranking_cost = null, finance_unranked]",
        rc.get("rankable") is False
        and rc.get("ranking_cost") is None
        and bool(c.get("finance_unranked"))
        and bool(rc.get("errors")),
        f"rankable={rc.get('rankable')} ranking_cost={rc.get('ranking_cost')} "
        f"unranked={len(c.get('finance_unranked') or [])} errors={rc.get('errors')}",
    )


def case_e06(ck: Checker, ctx):
    q = (
        "Listing into finance_node, populate valid cost/summary fields and commute minutes (via geocoding if "
        "needed), align ranking/state contracts across supervisor and finance, and accurately reflect "
        "missing/uncomputed commute data in reporter checks."
    )
    item = ctx.listing("R22477821")
    inp = item.inputs
    listing = Listing(
        source="591",
        source_id=item.source_id,
        rent_ntd=item.rent_ntd,
        address=inp.address,
        area_ping=inp.area_ping,
        floor=inp.floor,
        age_years=inp.age_years,
        room_type=inp.room_type,
        included_fees=inp.included_fees,
        service_fee=inp.service_fee,
    )
    profile = {"commute_address": "臺北市文山區指南路二段64號", "budget_monthly_ntd": 15000}
    state = {
        "listing": listing,
        "location": ctx.location(item),
        "asking_rent_ntd": item.rent_ntd,
        "user_profile": profile,
    }
    with LLMProbe(block=True).active():
        out = finance_node(state)
    mc = out.get("monthly_cost") or {}
    res = (out.get("finance_results") or [{}])[0]
    ck.ok(
        "monthly_cost_schema_and_rent",
        q + " [populate valid cost/summary fields]",
        bool(mc)
        and set(mc) <= set(FinanceMonthlyCost.__annotations__)
        and mc.get("rent_ntd") == item.rent_ntd,
        f"monthly_cost={mc}; output keys={sorted(out)}",
    )
    ck.ok(
        "net_total_populated",
        q + " [populate valid cost/summary fields]",
        mc.get("net_total_ntd") is not None,
        f"net_total_ntd={mc.get('net_total_ntd')} data_quality={mc.get('data_quality')} missing={res.get('missing_info')}",
    )
    minutes = res.get("commute_one_way_minutes")
    ck.ok(
        "commute_minutes_via_geocoding",
        q + " [commute minutes (via geocoding if needed)]",
        isinstance(minutes, int),
        f"commute_one_way_minutes={minutes} notes={out.get('finance_notes')}",
    )
    ranked = bool(out.get("finance_ranking"))
    ck.ok(
        "ranking_state_contract_aligned",
        q + " [align ranking/state contracts]",
        ranked == (mc.get("net_total_ntd") is not None)
        and (ranked or bool(out.get("finance_unranked"))),
        f"finance_ranking={len(out.get('finance_ranking') or [])} unranked={len(out.get('finance_unranked') or [])}",
    )
    fin = check_finance(out, profile)
    com = check_commute(out, profile)
    ck.ok(
        "reporter_commute_check_matches_data",
        q + " [reflect missing/uncomputed commute data in reporter checks]",
        com is not None and com["passed"] == isinstance(minutes, int),
        f"commute check={com}",
    )
    ck.ok(
        "reporter_finance_check_matches_data",
        q + " [reflect missing data in reporter checks]",
        fin["passed"] == (mc.get("net_total_ntd") is not None),
        f"finance check={fin}",
    )
    ck.not_verified(
        "budget_monthly_ntd_used",
        q + " [user_profile budget]",
        "表格沒有說明預算欄位在 finance_node 的預期行為；這裡只確認它被傳入，不檢查是否被使用",
    )


CASES = {
    "D-01": ("Dispatch", case_d01, 1),
    "D-02": ("Dispatch", case_d02, 1),
    "S-01": ("Spatial", case_s01, 3),
    "S-02": ("Spatial", case_s02, 3),
    "R-01": ("Report", case_r01, 1),
    "R-02": ("Report", case_r02, 1),
    "SC-01": ("Scheduler", case_sc01, 1),
    "SC-02": ("Scheduler", case_sc02, 1),
    "M-01": ("Market", case_m01, 1),
    "M-02": ("Market", case_m02, 1),
    "C-01": ("Critic", case_c01, 1),
    "C-02": ("Critic", case_c02, 1),
    "F-01": ("Finance", case_f01, 1),
    "F-02": ("Finance", case_f02, 1),
    "E-06": ("Finance", case_e06, 1),
}
