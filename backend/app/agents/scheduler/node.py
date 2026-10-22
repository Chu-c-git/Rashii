"""4. 行程管家 Agent：在房東時段限制下排一日看房路線（報告表 7）。

建議做成獨立的一張圖（使用者選好候選物件後才觸發），有自己的 State。
"""


def scheduler_node(state: dict) -> dict:
    """TODO(練習 8)：
      1. 呼叫 tools/maps.py 取得物件之間的交通時間矩陣
      2. 呼叫 tools/route_solver.py 求解
      3. 無解時讓 LLM 根據衝突診斷產生替代方案（改搭計程車/剔除物件/改約）並估算代價
      4. 改約訊息只產生草稿，由使用者確認後自行發送（報告第七節）
    """
    raise NotImplementedError("TODO(練習 8)")
