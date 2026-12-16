"""比較案例 API：給聊天頁地圖用，回傳物件周邊的過往租金案例（H3 六角格 + 懸停提示）。

唯讀；資料經 RentalRepository 取得。資料庫冷查詢偶爾會逾時，所以失敗時重試一次；
成功的結果以記憶體快取 10 分鐘，避免地圖拖曳時重複查詢。
"""

import logging
import threading
import time
from collections import OrderedDict
from typing import Annotated, Literal

import h3
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.agents.state import RoomType
from app.data.repository import H3_RESOLUTION, ComparableRow, RentalRepository, RepositoryError
from app.data.repository import get_rental_repository as _build_repository

logger = logging.getLogger(__name__)

router = APIRouter(tags=["comparables"])

CACHE_MAX_ENTRIES = 128  # 快取最多幾筆
CACHE_TTL_SECONDS = 600  # 快取有效秒數（10 分鐘）
COORD_DECIMALS = 4  # 座標四捨五入位數（約 11 公尺）

# 資料來源對應：前兩者為 591 刊登價，lvr 為實價登錄成交價
_SOURCE_LABEL = {"rental591": "591", "rental591_history": "591", "lvr": "實價登錄"}


# ---------- 回應 ----------


class ComparableItem(BaseModel):
    id: str = Field(description="跨來源唯一編號，格式「原始來源:來源編號」")
    source: Literal["591", "實價登錄"] = Field(description="資料來源")
    price_kind: Literal["刊登價", "成交價"] = Field(description="591 為刊登價，實價登錄為成交價")
    h3: str = Field(description="案例所在的 H3 六角格編號")
    lat: float = Field(description="緯度")
    lng: float = Field(description="經度")
    room_type: str = Field(description="統一房型")
    building_type: str | None = Field(None, description="建物型態")
    rent_ntd: int = Field(description="租金（元/月）")
    area_ping: float | None = Field(None, description="坪數（坪）")
    floor: int | None = Field(None, description="樓層；負數為地下樓層")
    date: str = Field(description="刊登或成交日期（ISO 格式）")
    date_precision: Literal["day", "month"] = Field(
        description="日期精確度；591 歷史資料只精確到月"
    )
    distance_m: float = Field(description="與查詢點的直線距離（公尺）")


class ComparablesResponse(BaseModel):
    center: list[float] = Field(description="查詢中心 [緯度, 經度]（已四捨五入）")
    h3_resolution: int = Field(description="H3 解析度")
    items: list[ComparableItem] = Field(description="比較案例，由近到遠")


# ---------- 快取 ----------

_cache: OrderedDict[tuple, tuple[float, ComparablesResponse]] = OrderedDict()
_cache_lock = threading.Lock()
_clock = time.monotonic  # 測試可替換


def clear_cache() -> None:
    with _cache_lock:
        _cache.clear()


def _cache_get(key: tuple) -> ComparablesResponse | None:
    with _cache_lock:
        hit = _cache.get(key)
        if hit is None:
            return None
        if _clock() - hit[0] > CACHE_TTL_SECONDS:
            del _cache[key]
            return None
        _cache.move_to_end(key)
        return hit[1]


def _cache_put(key: tuple, value: ComparablesResponse) -> None:
    with _cache_lock:
        _cache[key] = (_clock(), value)
        _cache.move_to_end(key)
        while len(_cache) > CACHE_MAX_ENTRIES:
            _cache.popitem(last=False)


# ---------- 端點 ----------


def get_repository() -> RentalRepository | None:
    """FastAPI 依賴；測試用 app.dependency_overrides 換掉。"""
    return _build_repository()


Repository = Annotated[RentalRepository | None, Depends(get_repository)]


def _to_item(row: ComparableRow) -> ComparableItem:
    source = row["source"]
    label = _SOURCE_LABEL[source]
    return ComparableItem(
        id=f"{source}:{row['source_id']}",
        source=label,
        price_kind="成交價" if source == "lvr" else "刊登價",
        h3=h3.latlng_to_cell(row["lat"], row["lng"], H3_RESOLUTION),
        lat=row["lat"],
        lng=row["lng"],
        room_type=row["room_type"],
        building_type=row.get("building_type"),
        rent_ntd=round(row["rent_twd_per_month"]),
        area_ping=row.get("area_ping"),
        floor=row.get("floor"),
        date=row["event_date"],
        date_precision="month" if source == "rental591_history" else "day",
        distance_m=row["distance_m"],
    )


def _query(
    repo: RentalRepository, lat: float, lng: float, radius_m: int, months: int, room_type
) -> list[ComparableRow]:
    """查詢一次；RepositoryError 時重試一次（冷查詢逾時第二次通常會成功）。"""
    for attempt in (1, 2):
        try:
            return repo.find_comparables(lat, lng, radius_m, months, room_type=room_type)
        except RepositoryError:
            logger.exception("查詢比較案例失敗（第 %d 次）", attempt)
    raise HTTPException(status_code=503, detail="資料庫暫時無法查詢，請稍後再試")


@router.get("/comparables", response_model=ComparablesResponse)
def get_comparables(
    repo: Repository,
    lat: Annotated[float, Query(ge=-90, le=90, description="緯度")],
    lng: Annotated[float, Query(ge=-180, le=180, description="經度")],
    radius_m: Annotated[int, Query(ge=100, le=1500, description="搜尋半徑（公尺）")] = 600,
    months: Annotated[int, Query(ge=1, le=36, description="往回幾個月")] = 24,
    room_type: Annotated[RoomType | None, Query(description="統一房型；不給代表不限")] = None,
) -> ComparablesResponse:
    if repo is None:
        raise HTTPException(status_code=503, detail="資料庫尚未設定")
    lat, lng = round(lat, COORD_DECIMALS), round(lng, COORD_DECIMALS)
    key = (lat, lng, radius_m, months, room_type)
    cached = _cache_get(key)
    if cached is not None:
        return cached
    rows = _query(repo, lat, lng, radius_m, months, room_type)
    result = ComparablesResponse(
        center=[lat, lng], h3_resolution=H3_RESOLUTION, items=[_to_item(r) for r in rows]
    )
    _cache_put(key, result)
    return result
