"""行為檢查的共用工具：檢查結果、LLM 探針（計數／封鎖）、圖的執行與 interrupt 處理。

狀態只有三種：pass、fail、not_verified。not_verified 一律附原因，不算通過，單獨列出。
"""

import json
import re
import threading
import uuid
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from langgraph.types import Command
from pydantic import BaseModel

from eval import calls

PASS, FAIL, NOT_VERIFIED = "pass", "fail", "not_verified"
STUDIO_DIR = Path(__file__).resolve().parents[2] / "studio_inputs"


@dataclass
class Check:
    """一項具名的確定性檢查，quote 是它對應的表格原文。"""

    case: str
    name: str
    quote: str
    status: str
    detail: str = ""
    known_gap: str | None = None

    @property
    def key(self) -> str:
        return f"{self.case}.{self.name}"


class Checker:
    """收集一個案例一次執行的所有檢查結果。"""

    def __init__(self, case: str):
        self.case = case
        self.items: list[Check] = []

    def ok(self, name: str, quote: str, condition: bool, detail: str = "", known_gap=None):
        status = PASS if condition else FAIL
        self.items.append(Check(self.case, name, quote, status, detail, known_gap))
        return condition

    def not_verified(self, name: str, quote: str, reason: str):
        self.items.append(Check(self.case, name, quote, NOT_VERIFIED, reason))

    def as_dicts(self) -> list[dict]:
        return [asdict(i) for i in self.items]


# ---------------------------------------------------------------- LLM 探針
class LLMProbe:
    """包住 ChatGoogleGenerativeAI._generate：計次，必要時直接封鎖（證明「零 LLM」）。"""

    def __init__(self, block: bool = False, label: str = "behavior"):
        self.block, self.label, self.attempts = block, label, 0
        self._lock = threading.Lock()

    @contextmanager
    def active(self):
        from langchain_google_genai import ChatGoogleGenerativeAI

        original = ChatGoogleGenerativeAI._generate
        probe = self

        def wrapped(self_, *args, **kwargs):
            with probe._lock:
                probe.attempts += 1
            if probe.block:
                raise RuntimeError("LLM blocked by eval probe")
            calls.record(probe.label)
            return original(self_, *args, **kwargs)

        ChatGoogleGenerativeAI._generate = wrapped
        try:
            yield self
        finally:
            ChatGoogleGenerativeAI._generate = original


# ---------------------------------------------------------------- 圖的執行
@dataclass
class GraphRun:
    values: dict
    interrupts: list[dict] = field(default_factory=list)  # 依序遇到的 interrupt 內容
    answers: list[Any] = field(default_factory=list)  # 對應送出的 resume
    tasks: list[tuple[str, int]] = field(default_factory=list)  # (節點名, superstep)
    updates: list[tuple[str, dict]] = field(default_factory=list)  # (節點名, 該節點輸出)
    sub_tasks: list[tuple[str, int]] = field(
        default_factory=list
    )  # 子圖內的節點（如 estimate 內的 spatial/market/critic）
    sub_updates: list[tuple[str, dict]] = field(default_factory=list)  # 子圖內各節點的輸出
    pending_interrupt: bool = False  # 結束時仍停在 interrupt
    error: str | None = None


def to_plain(value: Any) -> Any:
    """Pydantic、dataclass 轉成可存成 JSON 的 dict／list。"""
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if isinstance(value, dict):
        return {k: to_plain(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [to_plain(v) for v in value]
    if hasattr(value, "content") and hasattr(value, "type"):
        return {"type": value.type, "content": value.content}
    return value


def run_graph(
    graph,
    input_state: dict,
    resolver: Callable[[dict], Any] | None = None,
    max_resumes: int = 8,
    recursion_limit: int = 80,
) -> GraphRun:
    """執行一張（有 checkpointer 的）圖；遇到 interrupt 就用 resolver 的回答繼續。

    resolver(interrupt 內容) 回傳 resume 值；回傳 None 代表不回答、停在這裡。
    """
    config = {"configurable": {"thread_id": str(uuid.uuid4())}, "recursion_limit": recursion_limit}
    run = GraphRun(values={})
    payload: Any = input_state
    try:
        for _ in range(max_resumes + 1):
            for ns, mode, chunk in graph.stream(
                payload, config, stream_mode=["updates", "debug"], subgraphs=True
            ):
                top = not ns  # 頂層節點與子圖節點分開記，避免 superstep 編號互相混淆
                if mode == "debug" and chunk.get("type") == "task":
                    target = run.tasks if top else run.sub_tasks
                    target.append((chunk["payload"]["name"], chunk["step"]))
                elif mode == "updates":
                    for node, out in chunk.items():
                        if node != "__interrupt__" and isinstance(out, dict):
                            (run.updates if top else run.sub_updates).append((node, out))
            snapshot = graph.get_state(config)
            run.values = dict(snapshot.values)
            if not snapshot.interrupts:
                run.pending_interrupt = False
                break
            run.pending_interrupt = True
            value = snapshot.interrupts[0].value
            run.interrupts.append(to_plain(value))
            answer = resolver(value) if resolver else None
            if answer is None:
                break
            run.answers.append(answer)
            payload = Command(resume=answer)
    except Exception as exc:  # 節點崩潰：記錄下來讓檢查判定為失敗，不中斷整批
        run.error = f"{type(exc).__name__}: {str(exc)[:300]}"
    return run


def load_studio(agent: str, case: str) -> dict:
    """讀取 studio_inputs/<agent>/<case>.json，並把照片標記換成 data URL。"""
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "studio_build_inputs", STUDIO_DIR / "build_inputs.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    data = json.loads((STUDIO_DIR / agent / f"{case}.json").read_text(encoding="utf-8"))
    limit = data.get("photo_limit")
    data["input"] = module.resolve(data["input"], limit)
    if "resume" in data:
        data["resume"] = module.resolve(data["resume"], limit)
    return data


def find_key(obj: Any, key: str) -> list:
    """遞迴找出所有名為 key 的值（用來在巢狀輸出裡找欄位）。"""
    found = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == key:
                found.append(v)
            found += find_key(v, key)
    elif isinstance(obj, list):
        for v in obj:
            found += find_key(v, key)
    return found


def text_of(obj: Any) -> str:
    return json.dumps(to_plain(obj), ensure_ascii=False, default=str)


def has_any(text: str, words: list[str]) -> bool:
    return any(w in text for w in words)


def regex_any(text: str, patterns: list[str]) -> bool:
    return any(re.search(p, text) for p in patterns)
