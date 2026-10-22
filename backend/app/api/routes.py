from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.agents.graph import graph

router = APIRouter()


@router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


class EstimateRequest(BaseModel):
    address: str | None = None
    photos: list[str] = Field(
        default_factory=list, description="base64 圖片（練習 3 改成 multipart 上傳）"
    )


@router.post("/estimate")
async def estimate(req: EstimateRequest):
    """目前：一次跑完整張圖，回傳最終 state（可在 /docs 直接測試）。

    TODO(練習 5)：改成 SSE 串流，讓前端即時看到每個 Agent 的進度。
      - 用 sse_starlette.sse.EventSourceResponse 包一個 async generator
      - generator 內：
        `async for mode, chunk in graph.astream(..., stream_mode=["updates", "custom"])`
      - 每個 chunk 轉成 JSON 後 yield {"event": mode, "data": ...}
      - 注意 Pydantic 物件要先 .model_dump(mode="json") 再序列化
    """
    return await graph.ainvoke({"photos": req.photos, "address": req.address, "revision_count": 0})
