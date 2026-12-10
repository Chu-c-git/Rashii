"""3. 決策審查 Agent（Critic）：多面向檢核估價並歸因（報告表 7）。"""

from langgraph.graph import END

from app.agents.critic.rules import run_all_checks
from app.agents.state import (
    Comparable,
    CriticIssue,
    PropertyFeatures,
    RentEstimate,
    RentState,
)

MAX_REVISIONS = 2


def critic_node(state: RentState) -> dict:
    """規則版 Critic：多面向檢核 → 歸因 → 退回、放行或交給使用者。

    判斷順序：
      1. 沒有估價，或市場分析標示「樣本不足」→ escalate（不硬退回）
      2. 跑全部規則；沒有問題 → approve
      3. 已退回 MAX_REVISIONS 次，或問題沒有比上一輪少 → escalate（低信心輸出）
      4. 有特徵問題 → redo_features（特徵是估價的上游，優先修）；否則 → redo_market

    重複低信心欄位（#19 C2）：同一個特徵上一輪已被點名、退回重看後仍低信心或沒有值，
    代表照片本身無法判斷，不再為它退回空間鑑識；改在 critic_notes 註明需使用者確認或補照。
    只剩這類問題時直接 escalate；還有其他可修的問題時，照常退回處理那些。

    TODO(練習 2 進階)：
      - 改用 LLM 檢核（規則保留作為保底），可處理「偏離有合理原因」→ approve 並註記
      - data_conflicts（任務分派 Agent 提案中的欄位）上線後，納入特徵歸因
      - 退回原因寫入長期記憶（Reflexion），同類物件下次優先檢查
    """
    revision_count = state.get("revision_count", 0)
    round_no = revision_count + 1
    # Studio 或 API 直接輸入時，欄位會是 dict；統一轉成 Pydantic 物件再檢核
    estimate = _as_model(state.get("estimate"), RentEstimate)
    features = _as_model(state.get("features"), PropertyFeatures)
    comparables = [_as_model(c, Comparable) for c in state.get("comparables") or []]

    if estimate is None:
        return _result("escalate", ["沒有收到估價結果，無法審查"], round_no, issue_count=None)

    if estimate.insufficient_sample:
        return _result(
            "escalate",
            ["市場分析標示樣本不足，不勉強估價，請使用者補充資料"],
            round_no,
            issue_count=None,
        )

    issues = run_all_checks(estimate, features, comparables)
    notes = [i.message for i in issues]

    if not issues:
        return _result("approve", [], round_no, issue_count=0)

    # #19 C2：上一輪已點名、這一輪仍低信心的特徵 → 重看照片也沒用，不再為它退回
    stuck_fields = (
        _repeated_feature_fields(issues, state.get("critic_feedback"))
        if revision_count >= 1
        else []
    )
    fixable = [i for i in issues if not (i.target == "features" and i.field in stuck_fields)]
    if stuck_fields:
        notes = [
            f"特徵「{'、'.join(stuck_fields)}」連續兩輪信心不足，照片無法判斷，需使用者確認或補照",
            *notes,
        ]

    previous = state.get("critic_issue_count")
    if revision_count >= MAX_REVISIONS:
        return _result(
            "escalate",
            [f"已退回 {MAX_REVISIONS} 次仍有問題，以低信心輸出", *notes],
            round_no,
            issue_count=len(issues),
            feedback=issues,
        )
    if not fixable:
        # 剩下的問題都是照片無法判斷的欄位，再退回也不會改善
        return _result("escalate", notes, round_no, issue_count=len(issues), feedback=issues)
    # 只有真的退回過（revision_count ≥ 1）才比較「是否改善」；第一次審查沒有上一輪可比
    if revision_count >= 1 and previous is not None and len(issues) >= previous:
        return _result(
            "escalate",
            [
                f"重估後問題沒有減少（上一輪 {previous} 個，本輪 {len(issues)} 個），停止迴圈",
                *notes,
            ],
            round_no,
            issue_count=len(issues),
            feedback=issues,
        )

    verdict = "redo_features" if _has_target(fixable, "features") else "redo_market"
    result = _result(verdict, notes, round_no, issue_count=len(issues), feedback=issues)
    result["revision_count"] = revision_count + 1
    return result


def route_after_critic(state: RentState) -> str:
    """條件邊：決定 Critic 之後走去哪裡。

    - approve / escalate → 結束
    - redo_features → spatial
    - redo_market → market
    達上限的判斷由 critic_node 負責（會回 escalate）；這裡另設安全上限，
    即使 Critic 邏輯出錯也不會無限迴圈。
    """
    verdict = state.get("critic_verdict")
    if verdict in ("approve", "escalate") or state.get("revision_count", 0) > MAX_REVISIONS:
        return END
    if verdict == "redo_features":
        return "spatial"
    if verdict == "redo_market":
        return "market"
    # 未知的判定不應發生；保守起見直接結束，避免無限迴圈
    return END


def _as_model(value, model):
    """None 照舊；dict 轉成指定的 Pydantic 模型；已是模型就直接回傳。"""
    if value is None or isinstance(value, model):
        return value
    return model.model_validate(value)


_FEATURE_CODES = ("low_feature_confidence", "missing_feature_value")


def _repeated_feature_fields(issues: list[CriticIssue], previous_feedback) -> list[str]:
    """本輪與上一輪都被點名（低信心或沒有值）的特徵欄位，依本輪順序回傳。"""
    previous_fields = set()
    for item in previous_feedback or []:
        prev = _as_model(item, CriticIssue)
        if prev.code in _FEATURE_CODES and prev.field:
            previous_fields.add(prev.field)
    repeated: list[str] = []
    for issue in issues:
        if issue.code in _FEATURE_CODES and issue.field in previous_fields:
            if issue.field not in repeated:
                repeated.append(issue.field)
    return repeated


def _has_target(issues: list[CriticIssue], target: str) -> bool:
    return any(i.target == target for i in issues)


def _result(
    verdict: str,
    notes: list[str],
    round_no: int,
    issue_count: int | None,
    feedback: list[CriticIssue] | None = None,
) -> dict:
    """組成 Critic 的輸出；critic_feedback 是 critic_notes 的結構化版本。"""
    summary = "；".join(notes) if notes else "全部檢核通過"
    return {
        "critic_verdict": verdict,
        "critic_notes": notes,
        "critic_feedback": feedback or [],
        "critic_history": [f"第 {round_no} 輪：{verdict} — {summary}"],
        "critic_issue_count": issue_count,
    }
