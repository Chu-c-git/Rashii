"""驗證 studio_inputs/ 的情境檔：schema 檢查，以及（選用）離線實際執行。

  uv run python studio_inputs/validate_inputs.py              # 全部做 schema 驗證
  uv run python studio_inputs/validate_inputs.py --invoke     # 另外離線執行 offline_invoke 情境
  uv run python studio_inputs/validate_inputs.py --agent 5_finance --invoke --show  # 印出輸出

schema 驗證：
  - input 的 key 必須都在該圖的 State（TypedDict）裡；值用 Pydantic TypeAdapter 驗證型別
  - 巢狀欄位用 Pydantic 模型 model_validate：listing / features / estimate / comparables /
    critic_feedback（Listing、PropertyFeatures、RentEstimate、Comparable、CriticIssue）
  - 5_finance 依 finance_node 實際讀的 listings / tenant / assumptions 驗證
  - resume 只檢查 key 是否為該 Agent interrupt 接受的格式
  - 情境標 expect_schema_error = true 時（刻意的錯誤輸入），驗證失敗才算通過

離線執行（--invoke）：只執行標 offline_invoke = true 的情境，並把 Gemini、MCP、Google Maps、
Supabase 的入口換成「一呼叫就丟例外」的替身，確保不會連外；LangSmith tracing 也會關掉。
執行後依 offline_expect 檢查結果（key 用點號表示巢狀，例如 "report.verdict.label"、
"critic_feedback.0.code"；"__raises__" 表示預期丟出的例外類別名稱）。
"""

import argparse
import importlib.util
import json
import os
import sys
import uuid
from dataclasses import fields as dataclass_fields
from pathlib import Path
from typing import Any

# 必須在 import app 之前清掉外部服務設定（同 tests/conftest.py），避免讀到 .env 的金鑰
for _name in ("GOOGLE_MAPS_API_KEY", "SUPABASE_URL", "SUPABASE_KEY", "MCP_URL", "GOOGLE_API_KEY"):
    os.environ[_name] = ""
os.environ["LANGSMITH_TRACING"] = "false"
os.environ["LANGCHAIN_TRACING_V2"] = "false"

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from langgraph.checkpoint.memory import MemorySaver  # noqa: E402
from langgraph.graph import END, START, StateGraph  # noqa: E402
from langgraph.types import Command  # noqa: E402
from pydantic import BaseModel, TypeAdapter, ValidationError  # noqa: E402

from app.agents.finance.pipeline import FinanceAssumptions, ListingInput, TenantProfile  # noqa: E402
from app.agents.market.graph import MarketState  # noqa: E402
from app.agents.scheduler.state import CandidateInput, SchedulerState, UserConstraints  # noqa: E402
from app.agents.state import (  # noqa: E402
    Comparable,
    CriticIssue,
    Listing,
    PropertyFeatures,
    RentEstimate,
    RentState,
    SupervisorState,
)
from app.config import get_settings  # noqa: E402

get_settings.cache_clear()


def _load_build_module():
    spec = importlib.util.spec_from_file_location(
        "studio_build_inputs", Path(__file__).with_name("build_inputs.py")
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


build = _load_build_module()

STATE_BY_GRAPH: dict[str, Any] = {
    "0_dispatcher": SupervisorState,
    "1_spatial": RentState,
    "2_market": MarketState,
    "3_critic": RentState,
    "4_scheduler": SchedulerState,
    "6_reporter": SupervisorState,
}
NESTED_MODELS: dict[str, type[BaseModel]] = {
    "listing": Listing,
    "features": PropertyFeatures,
    "estimate": RentEstimate,
}
NESTED_MODEL_LISTS: dict[str, type[BaseModel]] = {
    "comparables": Comparable,
    "critic_feedback": CriticIssue,
}
FINANCE_KEYS = ("listings", "tenant", "assumptions")
# 各 Agent 的 interrupt 接受的 resume key（見各 node 的 interrupt 說明）
RESUME_KEYS: dict[str, set[str]] = {
    "0_dispatcher": {"photos", "address", "asking_rent_ntd"},
    "4_scheduler": {"choice", "updates", "landlord_reply", "cancel", "candidates", "constraints"},
    "6_reporter": {"photos", "user_profile", "skip"},
}


def state_keys(state_type: Any) -> set[str]:
    return set(state_type.__required_keys__) | set(state_type.__optional_keys__)


# ---------------------------------------------------------------- schema 驗證
def validate_state_input(graph: str, data: dict) -> tuple[list[str], list[str]]:
    """回傳 (errors, warnings)。"""
    errors: list[str] = []
    warnings: list[str] = []
    if not isinstance(data, dict):
        return [f"input 必須是 JSON 物件，收到 {type(data).__name__}"], warnings
    state_type = STATE_BY_GRAPH[graph]
    unknown = sorted(set(data) - state_keys(state_type))
    if unknown:
        errors.append(f"不在 {state_type.__name__} 的 key（Studio 會丟掉）：{unknown}")
    try:
        TypeAdapter(state_type).validate_python(data)
    except ValidationError as exc:
        errors.append(f"{state_type.__name__} 型別驗證失敗：{_short(exc)}")
    for key, model in NESTED_MODELS.items():
        if data.get(key) is not None:
            try:
                model.model_validate(data[key])
            except ValidationError as exc:
                errors.append(f"{key} 不符合 {model.__name__}：{_short(exc)}")
    for key, model in NESTED_MODEL_LISTS.items():
        for i, item in enumerate(data.get(key) or []):
            try:
                model.model_validate(item)
            except ValidationError as exc:
                errors.append(f"{key}[{i}] 不符合 {model.__name__}：{_short(exc)}")
    return errors, warnings


def _check_dataclass(label: str, cls: type, value: Any, errors: list, warnings: list) -> None:
    if not isinstance(value, dict):
        errors.append(f"{label} 必須是物件，收到 {type(value).__name__}")
        return
    names = {f.name for f in dataclass_fields(cls)}
    ignored = sorted(set(value) - names)
    if ignored:
        warnings.append(f"{label} 有 {cls.__name__} 沒有的欄位，finance_node 會忽略：{ignored}")
    try:
        TypeAdapter(cls).validate_python({k: v for k, v in value.items() if k in names})
    except ValidationError as exc:
        errors.append(f"{label} 不符合 {cls.__name__}：{_short(exc)}")


def validate_finance_input(data: dict) -> tuple[list[str], list[str]]:
    """5_finance：依 finance_node 實際讀的欄位驗證。"""
    errors: list[str] = []
    warnings: list[str] = []
    unknown = sorted(set(data) - set(FINANCE_KEYS))
    if unknown:
        errors.append(f"finance_node 不讀的 key：{unknown}")
    listings = data.get("listings") or []
    if not isinstance(listings, list):
        errors.append("listings 必須是陣列")
        listings = []
    for i, item in enumerate(listings):
        _check_dataclass(f"listings[{i}]", ListingInput, item, errors, warnings)
    tenant = {k: v for k, v in (data.get("tenant") or {}).items() if k != "commute_address"}
    # commute_address 由 finance_node 轉成 commute_destination，不是 TenantProfile 欄位
    _check_dataclass("tenant", TenantProfile, tenant, errors, warnings)
    _check_dataclass(
        "assumptions", FinanceAssumptions, data.get("assumptions") or {}, errors, warnings
    )
    return errors, warnings


def validate_resume(graph: str, values: list) -> list[str]:
    errors: list[str] = []
    allowed = RESUME_KEYS.get(graph)
    for i, value in enumerate(values, start=1):
        if allowed is None:
            errors.append(f"resume_{i}：{graph} 不會 interrupt，不應有 resume")
            continue
        if not isinstance(value, dict):
            errors.append(f"resume_{i} 必須是物件")
            continue
        unknown = sorted(set(value) - allowed)
        if unknown:
            errors.append(f"resume_{i} 有 interrupt 不接受的 key：{unknown}")
        try:
            if graph == "0_dispatcher":
                TypeAdapter(SupervisorState).validate_python(value)
            elif graph == "4_scheduler":
                TypeAdapter(UserConstraints).validate_python(value.get("constraints") or {})
                for patch in (value.get("candidates") or {}).values():
                    TypeAdapter(CandidateInput).validate_python(patch)
                for patch in (value.get("updates") or {}).values():
                    TypeAdapter(CandidateInput).validate_python(patch)
        except ValidationError as exc:
            errors.append(f"resume_{i} 型別驗證失敗：{_short(exc)}")
    return errors


def _short(exc: ValidationError) -> str:
    parts = [f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors()[:3]]
    more = f"（另有 {exc.error_count() - 3} 項）" if exc.error_count() > 3 else ""
    return "；".join(parts) + more


# ---------------------------------------------------------------- 離線執行
def _forbidden(name: str):
    def call(*args, **kwargs):
        raise RuntimeError(f"離線驗證禁止呼叫外部服務：{name}")

    return call


def block_external_services() -> None:
    """把會連外的入口換成替身（只在本程序內有效，不改任何檔案）。"""
    import app.agents.dispatcher.node as dispatcher_node
    import app.agents.finance.node as finance_node
    import app.agents.llm as llm
    import app.agents.market.graph as market_graph
    import app.agents.scheduler.node as scheduler_node
    import app.agents.spatial.node as spatial_node

    llm.get_llm = _forbidden("Gemini（get_llm）")
    spatial_node.get_llm = _forbidden("Gemini（spatial get_llm）")
    market_graph.get_llm = _forbidden("Gemini（market get_llm）")
    market_graph.get_market_tools = _forbidden("MCP／Supabase（get_market_tools）")
    dispatcher_node.get_maps_client = _forbidden("Google Maps（dispatcher）")
    finance_node.get_maps_client = lambda: None  # 無地圖服務：通勤地址不轉座標，只留說明
    dispatcher_node.get_listing_tools = _forbidden("591／MCP（dispatcher）")
    scheduler_node.get_maps_client = _forbidden("Google Maps（scheduler）")
    scheduler_node.get_rental_repository = _forbidden("Supabase（scheduler）")
    scheduler_node.get_scheduling_tools = _forbidden("MCP（scheduler）")


def _single_node(name: str, node, state_type) -> Any:
    builder = StateGraph(state_type)
    builder.add_node(name, node)
    builder.add_edge(START, name)
    builder.add_edge(name, END)
    return builder.compile(checkpointer=MemorySaver())


def run_offline(graph: str, data: dict, resume: list) -> dict:
    """離線執行一個情境，回傳最終 State（已轉成 JSON 型別）。"""
    from app.agents.critic.node import critic_node
    from app.agents.finance.graph import finance_graph
    from app.agents.market.graph import build_market_graph
    from app.agents.reporter.node import reporter_node
    from app.agents.spatial.node import spatial_node

    if graph == "5_finance":
        return to_jsonable(finance_graph.invoke(data))
    if graph == "2_market":
        return to_jsonable(build_market_graph().invoke(data))

    builders = {
        "1_spatial": ("spatial", spatial_node, RentState),
        "3_critic": ("critic", critic_node, RentState),
        "6_reporter": ("report", reporter_node, SupervisorState),
    }
    if graph not in builders:
        raise RuntimeError(f"{graph} 會呼叫外部服務，不支援離線執行")
    compiled = _single_node(*builders[graph])
    config = {"configurable": {"thread_id": str(uuid.uuid4())}}
    result = compiled.invoke(data, config)
    for value in resume:
        if "__interrupt__" not in result:
            raise RuntimeError("情境還有 resume，但圖沒有停在 interrupt")
        result = compiled.invoke(Command(resume=value), config)
    snapshot = compiled.get_state(config)
    state = to_jsonable(snapshot.values)
    if snapshot.interrupts:
        state["__interrupt__"] = [to_jsonable(i.value) for i in snapshot.interrupts]
    return state


def to_jsonable(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if isinstance(value, dict):
        return {k: to_jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_jsonable(v) for v in value]
    if hasattr(value, "content") and hasattr(value, "type"):  # LangChain 訊息
        return {"type": value.type, "content": value.content}
    return value


_MISSING = object()


def get_path(state: Any, path: str) -> Any:
    current = state
    for part in path.split("."):
        if isinstance(current, dict):
            current = current.get(part, _MISSING)
        elif isinstance(current, list) and part.isdigit() and int(part) < len(current):
            current = current[int(part)]
        else:
            return _MISSING
        if current is _MISSING:
            return _MISSING
    return current


def check_expectations(state: dict, expect: dict) -> list[str]:
    errors = []
    for path, wanted in expect.items():
        if path == "__raises__":
            continue
        actual = get_path(state, path)
        if actual is _MISSING:
            errors.append(f"{path}：輸出沒有這個欄位（預期 {wanted!r}）")
        elif actual != wanted:
            errors.append(f"{path}：預期 {wanted!r}，實際 {actual!r}")
    return errors


def summarize(state: dict) -> str:
    keys = (
        "critic_verdict",
        "revision_count",
        "critic_issue_count",
        "report.verdict",
        "rerun_requests",
        "pending_confirmations",
        "estimate.insufficient_sample",
        "features.warnings",
        "finance_ranking",
    )
    parts = []
    for key in keys:
        value = get_path(state, key)
        if value is not _MISSING:
            parts.append(f"{key}={json.dumps(value, ensure_ascii=False)}")
    if "__interrupt__" in state:
        parts.append("仍停在 interrupt")
    text = "；".join(parts)
    return text if len(text) < 400 else text[:400] + "…"


# ---------------------------------------------------------------- 主程式
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="驗證 Studio 情境檔")
    parser.add_argument("--agent", help="例如 3_critic、3 或 critic")
    parser.add_argument("--case", help="情境檔名（不含 .json）")
    parser.add_argument("--invoke", action="store_true", help="離線執行標 offline_invoke 的情境")
    parser.add_argument("--show", action="store_true", help="印出離線執行的完整輸出")
    args = parser.parse_args(argv)

    if args.invoke:
        block_external_services()

    failures = 0
    for path in build.find_cases(args.agent, args.case):
        label = f"{path.parent.name}/{path.stem}"
        try:
            data = build.load_case(path)
        except (json.JSONDecodeError, build.BuildError) as exc:
            print(f"[FAIL] {label}：情境檔格式錯誤：{exc}")
            failures += 1
            continue
        graph = data["graph"]
        if graph != path.parent.name:
            print(f"[FAIL] {label}：graph = {graph} 與資料夾不一致")
            failures += 1
            continue

        # 照片標記只檢查檔案存在（不轉 base64）
        try:
            inp = build.resolve(data["input"], build.photo_limit(data, None), encode=False)
            resume = build.resolve(data.get("resume") or [], None, encode=False)
        except build.BuildError as exc:
            print(f"[FAIL] {label}：照片標記錯誤：{exc}")
            failures += 1
            continue

        if graph == "5_finance":
            errors, warnings = validate_finance_input(inp)
        else:
            errors, warnings = validate_state_input(graph, inp)
        errors += validate_resume(graph, resume)

        if data.get("expect_schema_error"):
            if errors:
                print(f"[OK]   {label}：schema 預期失敗（刻意的錯誤輸入）→ {errors[0]}")
            else:
                print(f"[FAIL] {label}：標記 expect_schema_error，卻通過了驗證")
                failures += 1
        elif errors:
            print(f"[FAIL] {label}：" + "｜".join(errors))
            failures += 1
        else:
            print(f"[OK]   {label}：schema 驗證通過")
        for warning in warnings:
            print(f"       注意：{warning}")

        if not (args.invoke and data.get("offline_invoke")):
            continue
        expect = data.get("offline_expect") or {}
        try:
            full_input = build.resolve(data["input"], build.photo_limit(data, None))
            full_resume = build.resolve(data.get("resume") or [], None)
            state = run_offline(graph, full_input, full_resume)
        except Exception as exc:  # 情境可能刻意觸發例外
            raised = type(exc).__name__
            if expect.get("__raises__") == raised:
                print(f"[OK]   {label}：離線執行如預期丟出 {raised}：{str(exc)[:120]}")
            else:
                print(f"[FAIL] {label}：離線執行丟出 {raised}：{str(exc)[:300]}")
                failures += 1
            continue
        if "__raises__" in expect:
            print(f"[FAIL] {label}：預期丟出 {expect['__raises__']}，但正常結束")
            failures += 1
            continue
        problems = check_expectations(state, expect)
        if problems:
            print(f"[FAIL] {label}：離線執行結果不符：" + "｜".join(problems))
            failures += 1
        else:
            print(f"[OK]   {label}：離線執行符合預期｜{summarize(state)}")
        if args.show:
            print(json.dumps(state, ensure_ascii=False, indent=2, default=str))

    print(f"\n{'全部通過' if failures == 0 else f'{failures} 個情境失敗'}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
