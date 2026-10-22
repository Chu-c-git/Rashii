"""5. 財務精算 Agent：每月真實居住成本與推薦排序（報告表 8）。

原則：所有數字都由 tools/ 內的純函式計算，LLM 只負責判斷「缺什麼、怎麼補、要問誰」。
"""


def finance_node(state: dict) -> dict:
    """TODO(練習 6 之後)：
      - 對每個物件呼叫 electricity / subsidy / 通勤成本工具
      - 欄位缺漏時判斷能否推估（標記為推估值）或產生問房東的問題清單
      - 敏感度分析：排名在不同假設下是否穩定，不穩定時指出最關鍵的不確定因素
    """
    raise NotImplementedError("TODO(練習 6)")
