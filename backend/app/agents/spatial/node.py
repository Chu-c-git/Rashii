"""1. 空間鑑識 Agent：照片 → 結構化物件特徵（報告表 4）。"""

import json
import logging

from langchain_core.messages import HumanMessage, SystemMessage

from app.agents.llm import get_llm
from app.agents.spatial.prompts import SYSTEM_PROMPT
from app.agents.state import PropertyFeatures, RentState
from app.tools.photo import PhotoError, prepare_photo

logger = logging.getLogger(__name__)


def normalize_photos(photos: list[str]) -> list[str]:
    """攤平被包成 JSON 陣列字串的照片（Studio 表單會把貼上的 ["..."] 整段當成一個字串）。"""
    result: list[str] = []
    for photo in photos:
        text = photo.strip()
        if text.startswith("["):
            try:
                items = json.loads(text)
            except json.JSONDecodeError:
                items = None
            if isinstance(items, list) and all(isinstance(i, str) for i in items):
                result.extend(items)
                continue
        result.append(photo)
    return result


def build_photo_content(photos: list[str]) -> tuple[list[dict], list[int]]:
    """組出 HumanMessage 的多模態內容，回傳 (內容, 無法使用的照片索引)。

    每張照片前標註「照片 N：」，讓 LLM 能填 source_photos；
    略過壞照片時 N 仍沿用原本的索引，才對得回 State 的 photos。
    """
    content: list[dict] = []
    rejected: list[int] = []
    for i, photo in enumerate(photos):
        try:
            data_url = prepare_photo(photo)
        except PhotoError as e:
            logger.warning("略過照片 %d：%s", i, e)
            rejected.append(i)
            continue
        content.append({"type": "text", "text": f"照片 {i}："})
        content.append({"type": "image_url", "image_url": data_url})
    return content, rejected


def rejected_photo_warnings(rejected: list[int]) -> list[str]:
    """告訴使用者哪幾張照片沒有用到（從第 1 張起算）；「請補」的用途見 failed_features。"""
    if not rejected:
        return []
    numbers = "、".join(str(i + 1) for i in rejected)
    return [f"第 {numbers} 張照片無法讀取，已略過；請補傳 JPG、PNG 或 WebP 照片，或略過"]


def failed_features(reason: str) -> PropertyFeatures:
    """Gemini 失敗時的降級輸出：特徵全空，流程照常往下走。

    訊息要保留「請補」：報告彙整靠這個關鍵字（PHOTO_REQUEST_KEYWORDS）請使用者重試，
    使用者略過時則列入待確認，不會默默忽略照片分析失敗。
    """
    return PropertyFeatures(
        warnings=[f"{reason}，未能分析照片，估價未參考屋況；請補傳照片重試，或略過"]
    )


def spatial_node(state: RentState) -> dict:
    """空間鑑識：呼叫 Gemini 看照片，回傳結構化的物件特徵。

    TODO(練習 3 進階)：內部「感知→規劃→行動→觀察→反思」迴圈
      - 信心不足的欄位重看照片，最多 3 輪；仍不足就產生補件請求
      - 被 Critic 退回時只處理 state["critic_notes"] 指出的問題
      - 迴圈可以寫成這個 Agent 自己的 subgraph
    """
    photos = normalize_photos(state.get("photos") or [])

    if not photos:
        return {"features": PropertyFeatures(warnings=["未提供照片，無法進行空間鑑識"])}

    content, rejected = build_photo_content(photos)
    photo_warnings = rejected_photo_warnings(rejected)
    if not content:  # 沒有任何一張能用，不必呼叫 Gemini
        return {"features": PropertyFeatures(warnings=photo_warnings)}

    features = analyze_photos(content)
    if photo_warnings:
        features = features.model_copy(update={"warnings": photo_warnings + features.warnings})
    return {"features": features}


def analyze_photos(content: list[dict]) -> PropertyFeatures:
    """呼叫 Gemini；失敗時回傳降級結果，不丟例外。"""
    messages = [SystemMessage(content=SYSTEM_PROMPT), HumanMessage(content=content)]
    llm = get_llm().with_structured_output(PropertyFeatures)
    try:
        features = llm.invoke(messages)
    except Exception as e:  # 逾時、429、結構化輸出解析失敗的例外型別各不相同，一律降級
        logger.warning("空間鑑識呼叫 Gemini 失敗", exc_info=True)
        return failed_features(_failure_reason(e))
    if features is None:  # 模型沒有照結構化格式回答
        return failed_features("Gemini 沒有回傳可用的結果")
    return features


def _failure_reason(error: Exception) -> str:
    """給使用者看的失敗原因；完整錯誤只寫進 log。"""
    text = f"{type(error).__name__} {error}".lower()
    if "timeout" in text or "timed out" in text or "deadline" in text:
        return "Gemini 逾時"
    if "429" in text or "resource_exhausted" in text:
        return "Gemini 用量超過上限（429）"
    return "Gemini 呼叫失敗"
