"""LangSmith 上傳前的遮蔽：照片（data URL、base64）一律換成 <image redacted>。

隱私規則：照片內容不得進入 LangSmith 的 inputs、outputs、metadata 或 error。
做法是自建 LangSmith Client 並掛上 anonymizer，再把它設成全域 client，
讓 LangChain／LangGraph 巢狀 trace 也走同一個 client（預設會用快取的、未遮蔽的 client）。
"""

import dataclasses
import re
from typing import Any

import langsmith.run_trees as run_trees
from langsmith import Client

REDACTED = "<image redacted>"
MIN_BASE64_RUN = 200  # 連續 base64 字元超過此長度（字元）就視為圖片資料
_DATA_URL = re.compile(r"data:[^,;\s]*;base64,", re.IGNORECASE)
_BASE64_RUN = re.compile(rf"[A-Za-z0-9+/_-]{{{MIN_BASE64_RUN},}}={{0,2}}")


def redact_text(text: str) -> str:
    """字串含 data URL 或長 base64 時整段換成 <image redacted>；一般文字不動。"""
    if _DATA_URL.search(text) or "base64," in text or _BASE64_RUN.search(text):
        return REDACTED
    return text


def redact(value: Any) -> Any:
    """遞迴處理 dict、list、tuple、pydantic 物件（含 LangChain 訊息）與 dataclass。"""
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, bytes | bytearray):
        return REDACTED
    if isinstance(value, dict):
        return {redact(k) if isinstance(k, str) else k: redact(v) for k, v in value.items()}
    if isinstance(value, list | tuple | set | frozenset):
        return [redact(v) for v in value]
    if hasattr(value, "model_dump") and not isinstance(value, type):
        return redact(value.model_dump())
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return redact(dataclasses.asdict(value))
    return value


def make_client(**kwargs) -> Client:
    """會遮蔽照片的 LangSmith Client，並設為全域 client（巢狀 trace 也會用它）。"""
    client = Client(anonymizer=redact, **kwargs)
    run_trees._CLIENT = client  # noqa: SLF001  langchain_core 透過 get_cached_client() 取用
    return client
