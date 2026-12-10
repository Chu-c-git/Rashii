"""聊天測試頁的 AG-UI 端點（前端 CopilotKit 用 HttpAgent 直接呼叫，不需 Node runtime）。

  POST /api/agui/{id}               AG-UI run（SSE）；id 見 /agents
  GET  /api/agui/agents             可選的圖清單
  GET  /api/agui/studio-inputs      backend/studio_inputs 的測試情境

interrupt 兩種格式都會送出：RUN_FINISHED 帶 outcome.type == "interrupt"（CopilotKit v2
useInterrupt 的標準流程），同時保留 legacy 的 on_interrupt 自訂事件。
圖用 MemorySaver：後端重啟後 thread_id 會失效。
"""

import json
import re
from pathlib import Path

from ag_ui_langgraph import LangGraphAgent, add_langgraph_fastapi_endpoint
from fastapi import APIRouter
from langgraph.checkpoint.memory import MemorySaver

from app.agents.chat.graph import build_chat_graph
from app.agents.dev_graphs import (
    critic_graph,
    dispatcher_graph,
    finance_graph,
    market_graph,
    reporter_graph,
    scheduler_graph,
    spatial_graph,
)
from app.agents.graph import graph as estimate_graph

router = APIRouter(prefix="/agui", tags=["agui"])

STUDIO_DIR = Path(__file__).resolve().parents[2] / "studio_inputs"
PHOTO_MARKERS = ("@photo:", "@photo_set:")

# (id, 顯示名稱, 說明, 圖)；rashii 是聊天外殼，其餘是 dev 子圖（id 同 langgraph.json）
DEV_GRAPHS = [
    ("estimate", "估價主線", "空間鑑識 → 市場分析 → Critic 迴圈", estimate_graph),
    ("0_dispatcher", "0 任務分派", "整理物件資料、決定任務計畫", dispatcher_graph),
    ("1_spatial", "1 空間鑑識", "看照片擷取物件特徵", spatial_graph),
    ("2_market", "2 市場分析", "查可比物件並估價", market_graph),
    ("3_critic", "3 Critic", "審查估價並決定是否退回", critic_graph),
    ("4_scheduler", "4 行程管家", "看房行程規劃", scheduler_graph),
    ("5_finance", "5 財務精算", "每月總成本試算", finance_graph),
    ("6_reporter", "6 報告彙整", "交叉檢查並產出報告", reporter_graph),
]

AGENTS: list[dict] = [
    {
        "id": "rashii",
        "label": "Rashii 總控（聊天）",
        "description": "完整流程：任務分派 → 估價 → 財務 ∥ 行程 → 報告",
        "kind": "chat",
    },
    *({"id": i, "label": label, "description": d, "kind": "dev"} for i, label, d, _ in DEV_GRAPHS),
]


def _register(agent_id: str, graph, description: str) -> None:
    agent = LangGraphAgent(
        name=agent_id,
        graph=graph,
        description=description,
        emit_interrupt_outcome=True,
    )
    add_langgraph_fastapi_endpoint(router, agent, f"/{agent_id}")


_register("rashii", build_chat_graph(MemorySaver()), AGENTS[0]["description"])
for _id, _label, _desc, _graph in DEV_GRAPHS:
    # 重新編譯成帶 checkpointer 的版本（AG-UI 需要 aget_state），不影響原本的圖
    _register(_id, _graph.builder.compile(checkpointer=MemorySaver()), _desc)


@router.get("/agents")
def list_agents() -> list[dict]:
    return AGENTS


def _read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _has_photo_marker(value) -> bool:
    if isinstance(value, str):
        return value.startswith(PHOTO_MARKERS)
    if isinstance(value, list):
        return any(_has_photo_marker(v) for v in value)
    if isinstance(value, dict):
        return any(_has_photo_marker(v) for v in value.values())
    return False


def load_studio_inputs(graph: str, base: Path = STUDIO_DIR) -> list[dict]:
    """讀 studio_inputs/{graph}/*.json；有 _build 版本（照片已展開）就優先用。"""
    if not re.fullmatch(r"\w+", graph):  # 擋掉路徑穿越
        return []
    result = []
    for path in sorted((base / graph).glob("*.json")):
        case = _read(path)
        built = base / "_build" / graph / f"{path.stem}.input.json"
        if built.exists():
            case_input = _read(built)
            resume = [_read(p) for p in sorted(built.parent.glob(f"{path.stem}.resume_*.json"))]
        else:
            case_input, resume = case["input"], case.get("resume") or []
        result.append(
            {
                "name": path.stem,
                "graph": case.get("graph", graph),
                "description": case.get("description", ""),
                "issues": case.get("issues") or [],
                "input": case_input,
                "resume": resume,
                "has_photo_markers": _has_photo_marker(case_input) or _has_photo_marker(resume),
            }
        )
    return result


@router.get("/studio-inputs")
def studio_inputs(graph: str) -> list[dict]:
    return load_studio_inputs(graph)
