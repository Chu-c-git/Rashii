"""3. 決策審查 Agent（Critic）：多面向檢核估價並歸因（報告表 7）。"""

from langgraph.graph import END

from app.agents.state import RentState

MAX_REVISIONS = 2


def critic_node(state: RentState) -> dict:
    """規則版 Critic：第一輪固定退回市場分析一次，用來驗證迴圈能跑。

    TODO(練習 2 進階)：改成 LLM 檢核
      - 偏離幅度、推理依據是否引用真實存在的特徵、比較案例品質、區間與信心是否一致
      - 自主歸因：特徵有問題 → redo_features；比較案例有問題 → redo_market；
        偏離有合理原因（如全新裝潢）→ approve 並註記
      - 判斷「上一輪沒有改善」：比對 critic_history 中上一輪的問題，沒有減少就停止
      - 退回原因寫入長期記憶（Reflexion），同類物件下次優先檢查
    """
    revision_count = state.get("revision_count", 0)

    if revision_count < 1:
        notes = ["（規則版）第一輪固定退回市場分析，驗證 Critic 迴圈"]
        return {
            "critic_verdict": "redo_market",
            "critic_notes": notes,
            "critic_history": [f"第 {revision_count + 1} 輪：redo_market — {notes[0]}"],
            "revision_count": revision_count + 1,
        }

    return {
        "critic_verdict": "approve",
        "critic_notes": [],
        "critic_history": [f"第 {revision_count + 1} 輪：approve"],
    }


def route_after_critic(state: RentState) -> str:
    """條件邊：決定 Critic 之後走去哪裡。

    - approve，或已退回 MAX_REVISIONS 次 → 結束（達上限時以低信心輸出、交給使用者判斷）
    - redo_features → spatial
    - redo_market → market
    """
    verdict = state.get("critic_verdict")
    if verdict == "approve" or state.get("revision_count", 0) >= MAX_REVISIONS:
        return END
    if verdict == "redo_features":
        return "spatial"
    if verdict == "redo_market":
        return "market"
    # 未知的判定不應發生；保守起見直接結束，避免無限迴圈
    return END
