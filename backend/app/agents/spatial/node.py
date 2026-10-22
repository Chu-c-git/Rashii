"""1. 空間鑑識 Agent：照片 → 結構化物件特徵（報告表 4）。"""

from app.agents.state import FieldEvidence, PropertyFeatures, RentState


def spatial_node(state: RentState) -> dict:
    """目前回傳假資料（mock），讓整張圖可以先跑通。

    TODO(練習 3)：改成真的呼叫 Gemini 看照片
      - llm = get_llm().with_structured_output(PropertyFeatures)
      - 訊息內容用多模態格式：[{"type": "text", ...}, {"type": "image_url", "image_url": ...}]
      - system prompt 寫在 prompts.py
    TODO(練習 3 進階)：內部「感知→規劃→行動→觀察→反思」迴圈
      - 信心不足的欄位重看照片，最多 3 輪；仍不足就產生補件請求
      - 被 Critic 退回時只處理 state["critic_notes"] 指出的問題
      - 迴圈可以寫成這個 Agent 自己的 subgraph
    """
    features = PropertyFeatures(
        building_type=FieldEvidence(value="電梯大樓", confidence=0.5),
        renovation_level=FieldEvidence(value="一般", confidence=0.5),
    )
    return {"features": features}
