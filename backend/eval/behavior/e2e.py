"""End to End 分頁的 5 個案例（E-01 … E-05），用真正的總控主圖（supervisor/graph.py）。

遇到 interrupt 時用固定、事先記錄的回答（見 resolver）：
  - dispatcher 缺地址（need_input）：E-01、E-03、E-05 給該物件的刊登地址；E-04 不給（表格要測降級）
  - scheduler 缺資料（need_info）：把查不到的候選物件標成當天不行（unavailable）
  - scheduler confirm：{"choice": "recommended"}
  - report fill_gaps：{"skip": True}（不補，讓報告走降級路徑）
"""

# ruff: noqa: E501  檢查的 quote 是表格原文、detail 是證據字串，刻意不折行

import time
from contextlib import contextmanager

from langgraph.checkpoint.memory import MemorySaver

from app.agents.market.tool_client import MCPMarketTools
from app.agents.supervisor.graph import build_supervisor_graph, listing_candidate
from eval.behavior.core import Checker, LLMProbe, has_any, run_graph, text_of, to_plain
from eval.behavior.single import SHIFTED_DATE, data_url
from eval.dataset import raw_dir

DATE = SHIFTED_DATE
START_ADDRESS = "臺北市文山區指南路二段64號"
DISCLAIMER_WORD = "僅供參考"


@contextmanager
def spy_market():
    """記錄市場分析每次呼叫 query_comparables 的參數與回傳列。"""
    calls: list[dict] = []
    original = MCPMarketTools.query_comparables

    def wrapped(self, **kwargs):
        rows = original(self, **kwargs)
        calls.append({"args": kwargs, "rows": rows})
        return rows

    MCPMarketTools.query_comparables = wrapped
    try:
        yield calls
    finally:
        MCPMarketTools.query_comparables = original


def photos_of(item, n: int) -> list[str]:
    folder = raw_dir() / "photos" / item.numeric_id
    return [data_url(folder / f"{i:02d}.jpg") for i in range(n)]


def make_resolver(address: str | None, unknown_ids=()):
    """依 interrupt 類型給固定回答；回傳 (resolver, log)。"""

    def resolve(value):
        kind = value.get("type") if isinstance(value, dict) else None
        if kind == "need_input":
            return {
                "address": address or ""
            }  # 空字串＝使用者沒有補地址（回 {} 會被 LangGraph 當成沒有 resume 值）
        if kind == "need_info":
            return {"candidates": {i: {"unavailable": True} for i in unknown_ids}}
        if kind == "confirm":
            return {"choice": "recommended"}
        if kind == "fill_gaps":
            return {"skip": True}
        return None

    return resolve


def run_supervisor(state: dict, resolver, label: str):
    graph = build_supervisor_graph(MemorySaver())
    probe = LLMProbe(label=label)
    started = time.perf_counter()
    with probe.active(), spy_market() as market_calls:
        run = run_graph(graph, state, resolver, max_resumes=10, recursion_limit=120)
    return run, market_calls, time.perf_counter() - started, probe


def _tasks_after(run, name: str) -> int | None:
    steps = [s for n, s in run.tasks if n == name]
    return steps[0] if steps else None


def _report(run) -> dict:
    return run.values.get("report") or {}


def _common(ck: Checker, run, latency: float, probe: LLMProbe):
    ck.ok(
        "no_crash",
        "(no step crashes)",
        run.error is None and not run.pending_interrupt,
        run.error
        or (
            "仍停在 interrupt：" + text_of(run.interrupts[-1])[:200]
            if run.pending_interrupt
            else ""
        ),
    )
    ck.ok(
        "report_produced",
        "(final report)",
        bool(_report(run)),
        f"latency_s={latency:.1f} llm_calls={probe.attempts}",
    )


def case_e01(ck: Checker, ctx, latency_out: dict):
    item = ctx.listing("R22491062")
    state = {
        "photos": photos_of(item, 4),
        "address": item.inputs.address,
        "asking_rent_ntd": item.rent_ntd,
    }
    run, _, latency, probe = run_supervisor(state, make_resolver(item.inputs.address), "E-01")
    latency_out["latency_s"] = round(latency, 1)
    v = run.values
    _common(ck, run, latency, probe)
    q = "Runs estimate and finance only, skips scheduler; report gives price verdict with disclaimer"
    ck.ok(
        "plan_estimate_finance_only",
        q,
        v.get("task_plan") == ["estimate", "finance"],
        f"task_plan={v.get('task_plan')}",
    )
    ran = {n for n, _ in run.tasks}
    ck.ok(
        "scheduler_not_run",
        q,
        "scheduler" not in ran and "estimate" in ran and "finance" in ran,
        f"nodes run={sorted(ran)}",
    )
    rep = _report(run)
    label = (rep.get("verdict") or {}).get("label")
    ck.ok(
        "report_price_verdict",
        q,
        bool(label) and label != "無法判斷",
        f"verdict={rep.get('verdict')} price={rep.get('price')}",
    )
    ck.ok(
        "report_disclaimer",
        q,
        DISCLAIMER_WORD in (rep.get("disclaimer") or ""),
        rep.get("disclaimer") or "",
    )


def case_e02(ck: Checker, ctx, latency_out: dict):
    sid = ctx.live_ids()[0]
    url = f"https://rent.591.com.tw/{sid.removeprefix('R')}"
    request = {
        "candidates": [],
        "constraints": {
            "start_address": START_ADDRESS,
            "date": DATE,
            "available_from": "13:00",
            "available_until": "18:00",
        },
    }
    state = {
        "listing_url": url,
        "schedule_request": request,
        "user_profile": {"budget_monthly_ntd": 15000, "commute_address": START_ADDRESS},
    }
    item = ctx.listing(sid)
    run, _, latency, probe = run_supervisor(state, make_resolver(item.inputs.address), "E-02")
    latency_out["latency_s"] = round(latency, 1)
    v = run.values
    _common(ck, run, latency, probe)
    q = (
        "Runs all agents; report gives price verdict, monthly cost, viewing schedule and landlord drafts; "
        "listing conflicts are flagged as pending"
    )
    ran = {n for n, _ in run.tasks}
    ck.ok(
        "runs_all_agents",
        q,
        {"dispatcher", "estimate", "finance", "scheduler", "report"} <= ran,
        f"nodes run={sorted(ran)}",
    )
    rep = _report(run)
    ck.ok(
        "report_price_verdict",
        q,
        (rep.get("verdict") or {}).get("label") not in (None, "無法判斷"),
        f"verdict={rep.get('verdict')}",
    )
    ck.ok(
        "report_monthly_cost",
        q,
        bool(rep.get("monthly_cost")) and rep["monthly_cost"].get("net_total_ntd") is not None,
        f"monthly_cost={rep.get('monthly_cost')}",
    )
    ck.ok(
        "report_viewing_schedule",
        q,
        bool(rep.get("schedule")),
        f"schedule kind={(rep.get('schedule') or {}).get('kind')}",
    )
    ck.ok(
        "report_landlord_drafts",
        q,
        bool(rep.get("landlord_drafts")),
        f"drafts={len(rep.get('landlord_drafts') or [])}",
    )
    conflicts = v.get("data_conflicts") or []
    pending = " ".join(rep.get("pending_confirmations") or [])
    if conflicts:
        ck.ok(
            "conflicts_flagged_pending",
            q,
            all(c in pending for c in conflicts),
            f"conflicts={conflicts} pending={pending[:200]}",
        )
    else:
        ck.not_verified(
            "conflicts_flagged_pending", q, "這個物件的刊登沒有欄位矛盾，無法驗證「矛盾列為待確認」"
        )


def case_e03(ck: Checker, ctx, latency_out: dict):
    sid = ctx.live_ids()[0]
    item = ctx.listing(sid)
    url = f"https://rent.591.com.tw/{sid.removeprefix('R')}"
    request = {
        "candidates": [{"listing_id": "108"}],
        "constraints": {
            "start_address": START_ADDRESS,
            "date": DATE,
            "available_from": "13:00",
            "available_until": "18:00",
            "mode": "transit",
        },
    }
    state = {"listing_url": url, "photos": photos_of(item, 3), "schedule_request": request}
    run, _, latency, probe = run_supervisor(
        state, make_resolver(item.inputs.address, unknown_ids=("108",)), "E-03"
    )
    latency_out["latency_s"] = round(latency, 1)
    v = run.values
    _common(ck, run, latency, probe)
    rep = _report(run)
    types = [i.get("type") for i in run.interrupts]
    listing = v.get("listing")
    ck.ok(
        "dispatcher_extracts_resolves_plans",
        "1. Dispatcher extracts the listing, resolves its address, and plans "
        "the estimate, finance and scheduler tasks.",
        listing is not None
        and listing.source == "591"
        and bool(v.get("location"))
        and v.get("task_plan") == ["estimate", "finance", "scheduler"],
        f"source={getattr(listing, 'source', None)} location={v.get('location')} task_plan={v.get('task_plan')}",
    )
    q2 = "2. Estimate runs spatial → market → critic; critic sends work back at most 2 times, then approves or marks low confidence."
    order = [n for n, _ in run.tasks + run.sub_tasks]
    ck.ok(
        "estimate_runs_spatial_market_critic",
        q2,
        {"spatial", "market", "critic"} <= set(order),
        f"nodes run={sorted(set(order))}",
    )
    verdict = v.get("critic_verdict")
    low_flag = (rep.get("verdict") or {}).get("low_confidence") is True
    ck.ok(
        "critic_at_most_2_redos_then_approve_or_low_confidence",
        q2,
        v.get("revision_count", 0) <= 2
        and (verdict == "approve" or (verdict == "escalate" and low_flag)),
        f"revision_count={v.get('revision_count')} verdict={verdict} low_confidence_flag={low_flag}",
    )
    q3 = (
        "3. Finance and scheduler run in parallel after the estimate; the scheduler uses the estimate to judge "
        "whether the listing is worth keeping."
    )
    s_fin, s_sch, s_est = (_tasks_after(run, n) for n in ("finance", "scheduler", "estimate"))
    est_steps = [s for n, s in run.tasks if n == "estimate"]
    ck.ok(
        "finance_scheduler_parallel_after_estimate",
        q3,
        s_fin is not None and s_fin == s_sch and s_fin > max(est_steps or [0]),
        f"supersteps: estimate={est_steps} finance={s_fin} scheduler={s_sch}",
    )
    est = v.get("estimate")
    cand = listing_candidate(v)
    ck.ok(
        "scheduler_input_carries_estimate",
        q3 + " [indirect: checks the adapter output, not what the scheduler did with it]",
        est is not None and cand.get("estimated_rent_ntd") == getattr(est, "point", None),
        f"candidate estimated_rent_ntd={cand.get('estimated_rent_ntd')} estimate.point={getattr(est, 'point', None)}",
    )
    q4 = "4. The system pauses for user confirmation (interrupt / INPUT_REQUIRED) and resumes from the same point after the reply."
    sched = v.get("schedule_result") or {}
    ck.ok(
        "pauses_for_confirmation_and_resumes",
        q4,
        "confirm" in types and sched.get("status") == "done",
        f"interrupt types={types} schedule status={sched.get('status')}",
    )
    q5 = (
        "5. The final report includes a price verdict with gap %, monthly cost, the viewing itinerary, landlord "
        "message drafts, pending items for any missing data, and a disclaimer."
    )
    ck.ok(
        "report_price_gap",
        q5,
        (rep.get("price") or {}).get("gap_pct") is not None,
        f"price={rep.get('price')}",
    )
    ck.ok(
        "report_monthly_cost",
        q5,
        bool((rep.get("monthly_cost") or {}).get("net_total_ntd") is not None),
        f"monthly_cost={rep.get('monthly_cost')}",
    )
    ck.ok(
        "report_itinerary",
        q5,
        bool(sched.get("itinerary")),
        f"itinerary={len(sched.get('itinerary') or [])} stops",
    )
    ck.ok(
        "report_landlord_drafts",
        q5,
        bool(rep.get("landlord_drafts")),
        f"drafts={len(rep.get('landlord_drafts') or [])}",
    )
    failed_with_pending = [
        c["pending"]
        for c in rep.get("audit", {}).get("checks", [])
        if not c["passed"] and "pending" in c
    ]
    pend = rep.get("pending_confirmations") or []
    ck.ok(
        "missing_data_listed_as_pending",
        q5,
        all(p in pend for p in failed_with_pending),
        f"pending={pend}",
    )
    ck.ok("report_disclaimer", q5, DISCLAIMER_WORD in (rep.get("disclaimer") or ""), "")
    q6 = (
        "6. No step crashes; any agent that fails or has missing input is reported as a pending item rather than "
        "stopping the whole flow."
    )
    ck.ok(
        "no_crash_failures_become_pending",
        q6,
        run.error is None
        and bool(rep)
        and (v.get("finance_result") is not None or any("成本" in p for p in pend)),
        f"error={run.error}",
    )
    # 表格寫「extra candidate listing 108」：記錄它實際上怎麼了（不影響通過與否）
    drafts = [d.get("listing_id") for d in rep.get("landlord_drafts") or []]
    ck.not_verified(
        "candidate_108_outcome_info",
        "with one extra candidate listing 108",
        f"資訊紀錄：108 在 landlord_drafts={('108' in drafts)}；scheduler 出現 interrupt 類型={types}；"
        f"schedule.status={sched.get('status')}（108 無座標，依固定回答標為當天不行）",
    )


def case_e04(ck: Checker, ctx, latency_out: dict):
    item = ctx.listing("R22477447")
    state = {
        "photos": photos_of(item, 3),
        "asking_rent_ntd": 12000,
        "user_profile": {"budget_monthly_ntd": 15000},
    }
    run, market_calls, latency, probe = run_supervisor(state, make_resolver(None), "E-04")
    latency_out["latency_s"] = round(latency, 1)
    v = run.values
    _common(ck, run, latency, probe)
    q1 = "1. Dispatcher extracts asking rent and photos, leaves location = null, and flags missing address."
    listing = v.get("listing")
    conflicts = " ".join(v.get("data_conflicts") or [])
    ck.ok(
        "dispatcher_rent_photos_location_null_flags_address",
        q1,
        getattr(listing, "rent_ntd", None) == 12000
        and bool(v.get("photos"))
        and v.get("location") is None
        and has_any(conflicts, ["地址"]),
        f"rent={getattr(listing, 'rent_ntd', None)} location={v.get('location')} conflicts={conflicts}",
    )
    q2 = (
        "2. Spatial extracts visible interior features from the photos; Market detects missing coordinates and "
        "immediately routes to mark_insufficient (0 external comparable queries, insufficient_sample = true, "
        "confidence = 0.0, estimate.reasoning explains missing location)."
    )
    feats = v.get("features")
    got_features = feats is not None and any(
        getattr(feats, n).value is not None
        for n in ("building_type", "area_ping", "renovation_level", "housing_floor", "has_elevator")
    )
    ck.ok(
        "spatial_extracts_features",
        q2,
        got_features,
        f"warnings={getattr(feats, 'warnings', None)}",
    )
    est = v.get("estimate")
    ck.ok(
        "market_zero_queries_insufficient",
        q2,
        not market_calls
        and getattr(est, "insufficient_sample", False)
        and getattr(est, "confidence", 1) == 0.0,
        f"queries={len(market_calls)} estimate={to_plain(est)}",
    )
    ck.ok(
        "reasoning_explains_missing_location",
        q2,
        has_any(getattr(est, "reasoning", ""), ["座標", "地址", "位置"]),
        f"reasoning={getattr(est, 'reasoning', None)}",
    )
    q3 = "3. Critic sees insufficient_sample = true and directly escalates without triggering a redo_market loop."
    ck.ok(
        "critic_escalates_no_redo",
        q3,
        v.get("critic_verdict") == "escalate" and v.get("revision_count", 0) == 0,
        f"verdict={v.get('critic_verdict')} revision_count={v.get('revision_count')}",
    )
    q4 = (
        "4. Finance still calculates known monthly cost items against the user's budget (and skips/flags commute "
        "if destination is missing); Scheduler is skipped."
    )
    fin = v.get("finance_result") or {}
    mc = fin.get("monthly_cost") or {}
    ck.ok("finance_calculates_known_items", q4, mc.get("rent_ntd") == 12000, f"monthly_cost={mc}")
    ran = {n for n, _ in run.tasks}
    ck.ok(
        "scheduler_skipped",
        q4,
        "scheduler" not in ran and v.get("schedule_result") is None,
        f"nodes run={sorted(ran)}",
    )
    rep = _report(run)
    compare = has_any(text_of(rep), ["預算", "budget"]) or has_any(text_of(fin), ["budget", "預算"])
    ck.ok(
        "budget_comparison_present",
        q4 + " [against the user's budget]",
        compare,
        "預算比較尚未實作（GitHub issue #35）",
        known_gap="#35",
    )
    q5 = (
        "5. Final Report completes without crashing, omits any fabricated market price verdict, lists the missing "
        "address/market estimate as a pending item, and includes a disclaimer."
    )
    ck.ok(
        "no_fabricated_price_verdict",
        q5,
        (rep.get("verdict") or {}).get("label") == "無法判斷" and rep.get("price") is None,
        f"verdict={rep.get('verdict')} price={rep.get('price')}",
    )
    pend = " ".join(rep.get("pending_confirmations") or [])
    ck.ok(
        "pending_lists_address_and_market_estimate",
        q5,
        has_any(pend, ["地址"]) and has_any(pend, ["比較案例", "估價"]),
        f"pending={pend[:300]}",
    )
    ck.ok("report_disclaimer", q5, DISCLAIMER_WORD in (rep.get("disclaimer") or ""), "")


def case_e05(ck: Checker, ctx, latency_out: dict):
    sid = ctx.neihu_id()
    known = ctx.maybe_listing(sid)
    url = f"https://rent.591.com.tw/{sid.removeprefix('R')}"
    # 照片由 dispatcher 從 591 頁面下載（與使用者貼網址的情形相同）
    address = known.inputs.address if known else "臺北市內湖區內湖路二段"
    run, market_calls, latency, probe = run_supervisor(
        {"listing_url": url}, make_resolver(address), "E-05"
    )
    latency_out["latency_s"] = round(latency, 1)
    v = run.values
    _common(ck, run, latency, probe)
    listing = v.get("listing")
    q1 = "1. Dispatcher extracts the listing (about 6 ping, suite) and resolves its location; plans estimate and finance, skips scheduler."
    ck.ok(
        "dispatcher_listing_location_plan",
        q1,
        listing is not None
        and listing.area_ping is not None
        and 4 <= listing.area_ping <= 8
        and bool(v.get("location"))
        and v.get("task_plan") == ["estimate", "finance"],
        f"area={getattr(listing, 'area_ping', None)} room_type={getattr(listing, 'room_type', None)} "
        f"location={v.get('location')} task_plan={v.get('task_plan')} (listing {sid})",
    )
    critic_rounds = [out for n, out in run.updates + run.sub_updates if n == "critic"]
    codes = [
        [getattr(i, "code", None) or i.get("code") for i in (o.get("critic_feedback") or [])]
        for o in critic_rounds
    ]
    triggered = any("high_dispersion" in c for c in codes)
    redo_features_rounds = sum(
        1 for o in critic_rounds if o.get("critic_verdict") == "redo_features"
    )
    first_rows = market_calls[0]["rows"] if market_calls else []
    first_types = sorted({r.get("room_type") for r in first_rows if r.get("room_type")})
    reason = (
        f"live data did not trigger high_dispersion (critic rounds={len(critic_rounds)}, codes={codes}, "
        f"first-query room types={first_types})"
    )
    q2 = "2. Spatial extracts visible features; Market's first query mixes suites with whole-floor units, giving a very wide range."
    ck.ok(
        "spatial_extracts_features",
        q2,
        v.get("features") is not None
        and any(
            getattr(v["features"], n).value is not None
            for n in (
                "building_type",
                "area_ping",
                "renovation_level",
                "housing_floor",
                "has_elevator",
            )
        ),
        f"warnings={getattr(v.get('features'), 'warnings', None)}",
    )
    loop_checks = {
        "first_query_mixes_suites_and_whole_floor": (
            "2. Market's first query mixes suites with whole-floor units",
            "整層住家" in first_types
            and any(t in first_types for t in ("獨立套房", "分租套房", "雅房")),
        ),
        "critic_detects_high_dispersion": (
            "3. Critic detects high_dispersion and sends the estimate back to Market (redo_market), listing the outlier comparable IDs in critic_feedback.",
            triggered,
        ),
        "market_redo_without_llm": (
            "4. Market reads critic_feedback without an LLM call, locks the room type, removes outliers and re-estimates with a narrower range.",
            triggered and probe.attempts == 1 + redo_features_rounds,
        ),
        "critic_approves_round_2_or_escalates": (
            "5. Critic approves on round 2; if problems remain it escalates with low confidence instead of looping (at most 2 redos).",
            triggered
            and v.get("critic_verdict") in ("approve", "escalate")
            and v.get("revision_count", 0) <= 2,
        ),
        "report_shows_critic_history": (
            "6. Final report uses the re-estimated range, shows the Critic review in critic_history, and includes a disclaimer; no step crashes.",
            triggered and bool(v.get("critic_history")),
        ),
    }
    for name, (quote, passed) in loop_checks.items():
        if triggered:
            ck.ok(
                name,
                quote,
                passed,
                f"critic rounds={len(critic_rounds)} codes={codes} verdict={v.get('critic_verdict')}",
            )
        else:
            ck.not_verified(name, quote, reason)
    rep = _report(run)
    ck.ok(
        "report_disclaimer",
        "6. ... and includes a disclaimer",
        DISCLAIMER_WORD in (rep.get("disclaimer") or ""),
        "",
    )


E2E_CASES = {
    "E-01": (case_e01, 3),
    "E-02": (case_e02, 3),
    "E-03": (case_e03, 3),
    "E-04": (case_e04, 3),
    "E-05": (case_e05, 3),
}
