from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.agents.graph import graph

router = APIRouter()


@router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


class EstimateRequest(BaseModel):
    address: str | None = None
    photos: list[str] = Field(default_factory=list, description="base64 圖片")


@router.post("/estimate")
async def estimate(req: EstimateRequest):
    """一次跑完整張估價圖，回傳最終 state（可在 /docs 直接測試）。

    這個端點不串流；需要即時看到各 Agent 進度時，改用 /api/agui（AG-UI，SSE）。
    """
    return await graph.ainvoke({"photos": req.photos, "address": req.address, "revision_count": 0})
