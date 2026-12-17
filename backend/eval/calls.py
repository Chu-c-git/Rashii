"""記錄 Gemini 呼叫次數：在模型層計數，寫入 data/processed/eval/gemini_calls.jsonl。

只計「呼叫一次模型」；模型內部因 429／逾時的自動重試不會被計入，所以實際次數可能略多。
"""

import contextvars
import json
import threading
import time
from contextlib import contextmanager

from eval.dataset import cache_dir

_label = contextvars.ContextVar("eval_call_label", default="unlabeled")
_lock = threading.Lock()
_installed = False


@contextmanager
def labeled(label: str):
    token = _label.set(label)
    try:
        yield
    finally:
        _label.reset(token)


def record(label: str | None = None) -> None:
    path = cache_dir() / "gemini_calls.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps({"ts": time.time(), "label": label or _label.get()})
    with _lock, path.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def install() -> None:
    """包住 ChatGoogleGenerativeAI._generate 計數；重複呼叫無副作用。"""
    global _installed
    if _installed:
        return
    from langchain_google_genai import ChatGoogleGenerativeAI

    original = ChatGoogleGenerativeAI._generate

    def counted(self, *args, **kwargs):
        record()
        return original(self, *args, **kwargs)

    ChatGoogleGenerativeAI._generate = counted
    _installed = True


def count() -> dict[str, int]:
    """依標籤彙總目前累計的呼叫次數。"""
    path = cache_dir() / "gemini_calls.jsonl"
    totals: dict[str, int] = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            label = json.loads(line)["label"]
            totals[label] = totals.get(label, 0) + 1
    return totals
