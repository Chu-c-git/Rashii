"""6. 報告彙整 Agent：交叉檢查各 Agent 的結果，補齊缺口後寫成報告（規劃書表 10）。

與 Critic 的分工：Critic 只審查估價本身並退回估價主線；
報告彙整檢查整份結果是否互相矛盾、是否有缺口。

退回方式（不改中間五個 Agent）：遇到可補齊的缺口，先 interrupt 問使用者，
把回答寫進輸入欄位（photos / user_profile），再產生 rerun_requests，由總控圖送回對應 Agent 重跑。
最多 MAX_RERUNS 輪；之後仍有缺口就列入待確認清單。

TODO：用 LLM 依使用者目標撰寫報告摘要，並在使用者追問時判斷只需解釋還是需要重算。
"""

import json

from langchain_core.messages import AIMessage
from langgraph.types import interrupt

from app.agents.critic.node import MAX_REVISIONS
from app.agents.reporter.checks import (
    CheckResult,
    check_commute,
    check_data_conflicts,
    check_dropped_cheapest,
    check_estimate,
    check_finance,
    check_photo_requests,
    field_of,
)
from app.agents.state import SupervisorState
from app.tools.price_gap import price_gap

MAX_RERUNS = 1
DISCLAIMER = "估價結果僅供參考，不具法律與鑑價效力。"


def run_checks(state: SupervisorState) -> list[CheckResult]:
    schedule = state.get("schedule_result") or {}
    finance = state.get("finance_result")
    checks: list[CheckResult] = [
        check_estimate(
            state.get("estimate"),
            state.get("critic_verdict"),
            state.get("revision_count", 0),
            MAX_REVISIONS,
        ),
        check_finance(finance, state.get("user_profile")),
    ]
    commute = check_commute(finance, state.get("user_profile"))
    if commute:
        checks.append(commute)
    if "scheduler" in (state.get("task_plan") or []):
        checks.append(
            check_dropped_cheapest(
                schedule.get("agent_messages") or [], (finance or {}).get("finance_ranking")
            )
        )
    checks += check_data_conflicts(state.get("data_conflicts") or [])
    checks += check_photo_requests(state.get("features"))
    return checks


def _normalize(value):
    """字串去掉前後空白；空字串視為沒填（None）。"""
    if isinstance(value, str):
        value = value.strip()
    return None if value in (None, "", [], {}) else value


def _valid_fee(value) -> bool:
    """管理費（元/月）要是 >= 0 的數字；0 是有效答案（沒有管理費）。"""
    return isinstance(value, int | float) and not isinstance(value, bool) and value >= 0


def apply_answer(state: SupervisorState, gaps: list[dict], answer: dict) -> dict:
    """把使用者對缺口的回答寫回輸入欄位；回傳要更新的欄位。

    只有回答真的帶來新資料才算有回答：空回答、skip、全是已有的照片、
    或與原值相同／空白的 user_profile 都不會出現在回傳值，也就不會退回重跑。
    格式不對的回答（photos 不是 list、user_profile 不是 dict）視為沒有回答。
    """
    updates: dict = {}
    if not isinstance(answer, dict):
        return updates
    if any(g["field"] == "photos" for g in gaps) and isinstance(answer.get("photos"), list):
        photos = list(state.get("photos") or [])
        merged = list(photos)
        for photo in answer["photos"]:
            if isinstance(photo, str) and photo.strip() and photo not in merged:
                merged.append(photo)
        if len(merged) > len(photos):
            updates["photos"] = merged
    if any(g["field"] == "user_profile" for g in gaps) and isinstance(
        answer.get("user_profile"), dict
    ):
        profile = state.get("user_profile") or {}
        changed = {
            k: _normalize(v)
            for k, v in answer["user_profile"].items()
            if _normalize(v) is not None
            and _normalize(v) != _normalize(profile.get(k))
            and (k != "mgmt_fee_monthly" or _valid_fee(v))
        }
        if changed:
            updates["user_profile"] = {**profile, **changed}
    return updates


def build_report(state: SupervisorState, checks: list[CheckResult], pending: list[str]) -> dict:
    """組出最終報告（格式見 rashii 流程頁的「評估報告預覽」）。"""
    listing = state.get("listing")
    estimate = state.get("estimate")
    asking = field_of(listing, "rent_ntd") or state.get("asking_rent_ntd")
    low_confidence = any(not c["passed"] and c["check"] == "估價可信度" for c in checks)

    price = None
    verdict = {"label": "無法判斷", "confidence": 0.0}
    if estimate is not None and asking and not field_of(estimate, "insufficient_sample", False):
        low, high = field_of(estimate, "low"), field_of(estimate, "high")
        point = field_of(estimate, "point")
        confidence = field_of(estimate, "confidence") or 0.0
        try:
            gap = price_gap(asking, low, high, point, confidence)
        except (TypeError, ValueError):
            gap = None  # 估價數值缺漏或不合理：報告照出，只是不判斷開價高低
        if gap is not None:
            price = {
                "asking_ntd": asking,
                "estimate": {"low": low, "point": point, "high": high},
                "gap_pct": gap.gap_pct,
                "point_gap_pct": gap.point_gap_pct,
            }
            verdict = {"label": gap.label, "confidence": confidence}
    if low_confidence:
        verdict["low_confidence"] = True

    schedule = state.get("schedule_result") or {}
    return {
        "listing_ref": {
            "source": field_of(listing, "source"),
            "id": field_of(listing, "source_id"),
        },
        "verdict": verdict,
        "price": price,
        "flags": [c for c in checks if not c["passed"]],
        "monthly_cost": (state.get("finance_result") or {}).get("monthly_cost"),
        "schedule": schedule.get("recommendation"),
        "landlord_drafts": schedule.get("landlord_drafts") or [],
        "pending_confirmations": pending,
        "audit": {"critic_history": state.get("critic_history") or [], "checks": checks},
        "disclaimer": DISCLAIMER,
    }


def reporter_node(state: SupervisorState) -> dict:
    checks = run_checks(state)
    gaps = [c["gap"] for c in checks if "gap" in c]
    rerun_count = state.get("rerun_count", 0)

    if gaps and rerun_count < MAX_RERUNS:
        # 恢復時傳入 {"photos": [...]} 或 {"user_profile": {...}}；不想補就傳 {"skip": True}
        answer = interrupt(
            {
                "type": "fill_gaps",
                "questions": [g["question"] for g in gaps],
                "gaps": gaps,
                "resume_format": {
                    "photos": "追加的照片",
                    "user_profile": "例：commute_address、mgmt_fee_monthly（元/月，0 代表沒有）",
                },
            }
        )
        updates = apply_answer(state, gaps, answer)
        old_profile = state.get("user_profile") or {}
        new_profile = updates.get("user_profile") or {}
        answered = [
            g
            for g in gaps
            if g["field"] in updates
            # 有指定 key 的缺口，只有那個欄位真的變了才算回答
            and (
                g["field"] != "user_profile"
                or "key" not in g
                or new_profile.get(g["key"]) != old_profile.get(g["key"])
            )
        ]
        if answered:
            agents = list(dict.fromkeys(g["agent"] for g in answered))
            return {
                **updates,
                "report_checks": checks,
                "rerun_requests": [
                    {
                        "agent": a,
                        "reason": "；".join(g["question"] for g in answered if g["agent"] == a),
                    }
                    for a in agents
                ],
                "rerun_count": rerun_count + 1,
            }

    pending = [c["pending"] for c in checks if "pending" in c]
    pending += [g["question"] for g in gaps]  # 沒補齊的缺口也列入待確認
    pending = list(dict.fromkeys(pending))  # 不同檢查可能列出同一句，去重
    report = build_report(state, checks, pending)
    return {
        "report": report,
        "report_checks": checks,
        "rerun_requests": [],
        "pending_confirmations": pending,
        # A2A：最後一則 AI 訊息即為 Task 的 Artifact
        "messages": [AIMessage(content=json.dumps(report, ensure_ascii=False, default=str))],
    }
