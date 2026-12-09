"""5. 財務精算 Agent：每月真實居住成本與推薦排序（報告表 8）。

原則：所有數字都由 tools/ 內的純函式計算，LLM 只負責判斷「缺什麼、怎麼補、要問誰」。

目前是「最小可跑骨架」：節點本身是確定性的（不呼叫 LLM、不需要 API key），
實際流程在 pipeline.py。

輸入（讀取 state 的這些 key；財務專用，尚未列入 state.py，之後要和組內討論再決定是否上收）：
- listings: list[dict]  物件清單（欄位見 pipeline.ListingInput，皆可缺漏）
- tenant: dict          使用者資料（student_category / is_taipei_registered /
                        occupants / commute_destination / commute_mode）
- assumptions: dict     覆寫假設值（見 pipeline.FinanceAssumptions）

輸出（皆以 finance_ 為前綴，避免與其他 Agent 的欄位衝突；金額單位元/月）：
  finance_results / finance_ranking / finance_unranked /
  finance_questions_for_landlord / finance_questions_for_tenant /
  finance_sensitivity / finance_notes

TODO(練習 6 之後)：
- 把純函數用 @tool 包裝（langchain_core.tools.tool），讓 LLM 版節點可以呼叫
- LLM 負責：把問題清單改寫成自然語言、解讀敏感度結果（不得自行算數字）
- 決定是否把 finance_* 欄位正式放進 state.py（需全組討論）
"""

from app.agents.finance.pipeline import run_finance


def finance_node(state: dict) -> dict:
    """對 state["listings"] 做單月成本試算、排序、缺漏問題清單與敏感度分析。"""
    return run_finance(
        listings=state.get("listings") or [],
        tenant=state.get("tenant") or {},
        assumptions=state.get("assumptions") or {},
        )