"""1. 空間鑑識 Agent：照片 → 結構化物件特徵（報告表 4）。"""

import base64
import binascii
import json
import re

from langchain_core.messages import HumanMessage, SystemMessage

from app.agents.llm import get_llm
from app.agents.spatial.prompts import SYSTEM_PROMPT
from app.agents.state import PropertyFeatures, RentState

DEFAULT_IMAGE_PREFIX = "data:image/jpeg;base64,"
DATA_URL_PATTERN = re.compile(r"data:(image/[\w.+-]+);base64,(.*)", re.DOTALL)


def to_data_url(photo: str) -> str:
    """把照片字串轉成 data URL；已經有 data: 前綴就沿用，沒有就補上 JPEG 前綴。

    base64 無效時直接丟 ValueError，避免亂碼送進 Gemini 只得到模糊的 400 錯誤。
    """
    photo = photo.strip()
    if photo.startswith("data:"):
        match = DATA_URL_PATTERN.fullmatch(photo)
        if match is None:
            raise ValueError(
                "照片 data URL 格式錯誤，應為 data:image/<格式>;base64,<資料>，"
                f"收到：{photo[:40]}..."
            )
        payload = match.group(2)
        data_url = photo
    else:
        payload = photo
        data_url = DEFAULT_IMAGE_PREFIX + photo

    try:
        base64.b64decode(payload, validate=True)
    except binascii.Error as e:
        raise ValueError(
            f"照片不是有效的 base64（{e}）。若在 Studio 表單貼上，"
            f'每個 photos 項目只放字串本身，不要包 ["..."]。收到：{photo[:40]}...'
        ) from e
    return data_url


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


def build_photo_content(photos: list[str]) -> list[dict]:
    """組出 HumanMessage 的多模態內容：每張照片前標註「照片 N：」，讓 LLM 能填 source_photos。"""
    content: list[dict] = []
    for i, photo in enumerate(photos):
        content.append({"type": "text", "text": f"照片 {i}："})
        content.append({"type": "image_url", "image_url": to_data_url(photo)})
    return content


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

    messages = [
        SystemMessage(content=SYSTEM_PROMPT),
        HumanMessage(content=build_photo_content(photos)),
    ]
    llm = get_llm().with_structured_output(PropertyFeatures)
    features = llm.invoke(messages)
    return {"features": features}
