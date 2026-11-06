"""Google_Maps_API：通勤時間 / 交通時間矩陣。API key 只存在後端。

目前階段：一律用「直線距離 × 繞路係數 ÷ 平均速度」估算，不呼叫 Google，避免開發期間花費。
之後換成 Google Routes API（Compute Route Matrix）時，只需改 distance_matrix，呼叫端不用動。
"""

import math
from typing import Literal

TravelMode = Literal["driving", "walking", "transit", "bicycling"]
LatLng = tuple[float, float]  # (緯度, 經度)

EARTH_RADIUS_KM = 6371.0
DETOUR_FACTOR = 1.3  # 實際路線通常比直線長，粗估 1.3 倍
AVERAGE_SPEED_KMH: dict[TravelMode, float] = {
    "walking": 4.5,
    "bicycling": 12.0,
    "driving": 20.0,  # 台北市區含紅綠燈與塞車的粗估
    "transit": 15.0,
}
TRANSIT_WAIT_MINUTES = 5  # 大眾運輸的平均候車時間（分鐘）


def haversine_km(a: LatLng, b: LatLng) -> float:
    """兩點之間的球面直線距離（公里）。"""
    lat1, lng1 = map(math.radians, a)
    lat2, lng2 = map(math.radians, b)
    d_lat = lat2 - lat1
    d_lng = lng2 - lng1
    h = math.sin(d_lat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(d_lng / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(h))


def estimate_travel_minutes(a: LatLng, b: LatLng, mode: TravelMode = "transit") -> int:
    """估算 a → b 的交通分鐘數（無條件進位，同一點回傳 0）。"""
    if a == b:
        return 0
    km = haversine_km(a, b) * DETOUR_FACTOR
    minutes = km / AVERAGE_SPEED_KMH[mode] * 60
    if mode == "transit":
        minutes += TRANSIT_WAIT_MINUTES
    return max(1, math.ceil(minutes))


def estimate_matrix(
    origins: list[LatLng], destinations: list[LatLng], mode: TravelMode = "transit"
) -> list[list[int]]:
    """估算版交通時間矩陣 result[i][j]（分鐘）。"""
    return [[estimate_travel_minutes(o, d, mode) for d in destinations] for o in origins]


def build_route_matrix(
    start: LatLng, stops: list[LatLng], mode: TravelMode = "transit"
) -> list[list[int]]:
    """組出給 route_solver 用的方陣：節點 0 是出發點，1..n 依序是各物件。"""
    points = [start, *stops]
    return estimate_matrix(points, points, mode)


async def distance_matrix(
    origins: list[LatLng],
    destinations: list[LatLng],
    mode: TravelMode = "transit",
) -> list[list[int]]:
    """回傳分鐘數矩陣 result[i][j]。

    目前回傳估算值。
    TODO(練習 8 最後一步)：換成 Google Routes API 的 computeRouteMatrix
      （舊版 Distance Matrix API 已列為 Legacy，新專案無法啟用）
      - 用 httpx.AsyncClient 呼叫，key 從 get_settings().google_maps_api_key 讀取
      - 大眾運輸要帶入出發時間（departureTime），結果才會接近實際班次
      - 依用量計費 → 加快取：相同 (origin, destination, mode) 不重複查詢
      - 沒有設定 key 時退回 estimate_matrix，方便組員在本機開發
    """
    return estimate_matrix(origins, destinations, mode)
