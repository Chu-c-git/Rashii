"""路線幾何 API：給地圖畫「實際走的路線」（步行／搭乘分段），而不是直線。

唯讀；呼叫 Google Routes API（金鑰只在後端）。每一段查詢失敗或查無路線時，該段回傳 null，
前端自行退回直線；沒有設定金鑰時整批回 null（仍是 200）。不回傳金鑰或 Google 的原始錯誤。
"""

import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, field_validator, model_validator

from app.tools.maps import GoogleMapsClient, LatLng, MapsError, TravelMode, get_maps_client

logger = logging.getLogger(__name__)

router = APIRouter(tags=["routes"])

MAX_LEGS = 10  # 單次請求最多幾段
MAX_WORKERS = 4  # 同時查詢的執行緒數
SAME_POINT_DECIMALS = 5  # 起訖點四捨五入位數（約 1 公尺），相同就不查


# ---------- 請求 / 回應 ----------


def _check_point(value: list[float]) -> list[float]:
    if len(value) != 2:
        raise ValueError("座標必須是 [緯度, 經度]")
    lat, lng = value
    if not (-90 <= lat <= 90 and -180 <= lng <= 180):
        raise ValueError("座標超出範圍")
    return value


def _check_time(value: str | None) -> str | None:
    if value is None:
        return None
    if datetime.fromisoformat(value).tzinfo is None:
        raise ValueError("時間必須是含時區的 RFC3339 格式")
    return value


class RouteLegRequest(BaseModel):
    origin: list[float] = Field(description="起點 [緯度, 經度]")
    destination: list[float] = Field(description="終點 [緯度, 經度]")
    departure_time: str | None = Field(None, description="出發時間（RFC3339）")
    arrival_time: str | None = Field(None, description="抵達時間（RFC3339，僅大眾運輸有效）")

    _origin = field_validator("origin", "destination")(_check_point)
    _times = field_validator("departure_time", "arrival_time")(_check_time)

    @model_validator(mode="after")
    def _one_time_only(self):
        if self.departure_time and self.arrival_time:
            raise ValueError("departure_time 與 arrival_time 只能擇一")
        return self


class RoutesRequest(BaseModel):
    mode: Literal["transit", "driving", "walking", "bicycling"] = Field(description="交通方式")
    legs: list[RouteLegRequest] = Field(min_length=1, max_length=MAX_LEGS)


class RouteSegment(BaseModel):
    kind: Literal["walk", "transit", "drive", "bicycle"]
    path: list[list[float]] = Field(description="線形 [[緯度, 經度], ...]")
    label: str | None = Field(None, description="路線名稱，例如「棕線」「236」")
    vehicle: str | None = Field(None, description="Google 車種，例如 SUBWAY、BUS")
    color: str | None = Field(None, description="路線顏色 #rrggbb")
    from_stop: str | None = Field(None, description="上車站名")
    to_stop: str | None = Field(None, description="下車站名")


class RouteLeg(BaseModel):
    minutes: int = Field(description="行駛時間（分鐘）")
    distance_m: int = Field(description="距離（公尺）")
    segments: list[RouteSegment]


class RoutesResponse(BaseModel):
    legs: list[RouteLeg | None] = Field(description="與請求同順序；查不到路線為 null")


# ---------- 端點 ----------


def get_client() -> GoogleMapsClient | None:
    """FastAPI 依賴；測試用 app.dependency_overrides 換掉。"""
    return get_maps_client()


Client = Annotated[GoogleMapsClient | None, Depends(get_client)]


def _rounded(p: list[float]) -> tuple[float, float]:
    return (round(p[0], SAME_POINT_DECIMALS), round(p[1], SAME_POINT_DECIMALS))


def _fetch_leg(client: GoogleMapsClient, mode: TravelMode, leg: RouteLegRequest) -> RouteLeg | None:
    if _rounded(leg.origin) == _rounded(leg.destination):
        return None  # 同一點不需要路線
    origin: LatLng = (leg.origin[0], leg.origin[1])
    destination: LatLng = (leg.destination[0], leg.destination[1])
    try:
        found = client.route_geometry(
            origin, destination, mode, leg.departure_time, leg.arrival_time
        )
    except MapsError:
        logger.exception("查詢路線幾何失敗")
        return None
    except Exception:  # 單段失敗不能拖垮整批
        logger.exception("路線幾何處理發生未預期錯誤")
        return None
    return RouteLeg(**found) if found else None


@router.post("/routes", response_model=RoutesResponse)
def post_routes(body: RoutesRequest, client: Client) -> RoutesResponse:
    if client is None:
        return RoutesResponse(legs=[None] * len(body.legs))
    with ThreadPoolExecutor(max_workers=min(MAX_WORKERS, len(body.legs))) as pool:
        legs = list(pool.map(lambda leg: _fetch_leg(client, body.mode, leg), body.legs))
    return RoutesResponse(legs=legs)
