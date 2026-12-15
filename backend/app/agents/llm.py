from functools import lru_cache

from langchain_google_genai import ChatGoogleGenerativeAI

from app.config import get_settings


@lru_cache
def get_llm(temperature: float = 0.2) -> ChatGoogleGenerativeAI:
    """所有 Agent 統一從這裡取得 LLM，之後要換模型或改用 GPT-4o 做對照實驗只需改這裡。"""
    settings = get_settings()
    if not settings.gemini_model:
        raise RuntimeError("請在 .env 設定 GEMINI_MODEL")
    return ChatGoogleGenerativeAI(
        model=settings.gemini_model,
        temperature=temperature,
        timeout=settings.gemini_timeout_sec,
        max_retries=settings.gemini_max_retries,
        google_api_key=settings.google_api_key or None,
    )
