"""Real_Estate_DB：實價登錄租賃 + g0v 591 刊登資料查詢工具。"""

# TODO(練習 9)：
#   - 用 @tool 包一個 query_comparables(lat, lng, radius_m, months, room_type) 給市場分析 Agent
#   - 實作只呼叫 app.data.repository 的介面，不直接讀檔
#     → 之後換成 Supabase 時，工具與 Agent 都不用改
#   - docstring 會成為 LLM 看到的工具說明，要寫清楚每個參數的意義與單位
