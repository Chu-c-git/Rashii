"""Google_Maps_API：通勤時間 / 距離矩陣。API key 只存在後端。"""

from typing import Literal

TravelMode = Literal["driving", "walking", "transit", "bicycling"]


async def distance_matrix(
    origins: list[tuple[float, float]],
    destinations: list[tuple[float, float]],
    mode: TravelMode = "transit",
) -> list[list[int]]:
    """回傳分鐘數矩陣 result[i][j]。

    TODO(練習 8)：
      - 用 httpx.AsyncClient 呼叫 Distance Matrix API（或 Routes API 的 computeRouteMatrix）
      - key 從 get_settings().google_maps_api_key 讀取
      - 依用量計費 → 加快取：相同 (origin, destination, mode) 不重複查詢
      - 開發階段可以先回傳以直線距離估算的假資料，避免花費
    """
    raise NotImplementedError("TODO(練習 8)")
