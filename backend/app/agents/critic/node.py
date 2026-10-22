"""3. 決策審查 Agent（Critic）：多面向檢核估價並歸因（報告表 6）。"""

from app.agents.state import RentState

MAX_REVISIONS = 2


def critic_node(state: RentState) -> dict:
    """TODO(練習 2)：先用簡單規則（例如 revision_count < 1 就退回一次）驗證迴圈能跑。

    之後改成 LLM 檢核：
      - 偏離幅度、推理依據是否引用真實存在的特徵、比較案例品質、區間與信心是否一致
      - 輸出 critic_verdict + critic_notes（具體指出要修什麼）
      - 每次退回要 revision_count + 1
    """
    raise NotImplementedError("TODO(練習 2)")


def route_after_critic(state: RentState) -> str:
    """條件邊：決定 Critic 之後走去哪裡。

    TODO(練習 2)：
      - approve 或 revision_count >= MAX_REVISIONS → 結束（回傳 END 或 "__end__"）
      - redo_features → "spatial"
      - redo_market → "market"
    思考：「上一輪沒有改善就停止」要怎麼判斷？需要在 State 多存什麼？
    """
    raise NotImplementedError("TODO(練習 2)")
