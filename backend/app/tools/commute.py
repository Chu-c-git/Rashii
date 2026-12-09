"""財務精算用的「兩點單趟通勤時間」工具。

只算起點 → 終點的單趟分鐘數；不建多點矩陣、不做路徑最佳化（行程管家 maps.py 的範圍）。
有金鑰且查到路線時採用 Google 結果；無金鑰、查無路線或發生錯誤時退回估算值
（source="fallback"，並以 reason 記錄原因），不中斷主流程。
API key 只存在後端：不寫入結果、不寫入 reason。

座標一律 (lat, lng)（緯度, 經度）。
"""

import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from app.tools.maps import GoogleMapsClient, LatLng, MapsError, TravelMode, _cache_key

# fetcher(origin, destination, mode, api_key) -> 單趟分鐘數；查無路線回傳 None
CommuteFetcher = Callable[[LatLng, LatLng, TravelMode, str], int | None]

EARTH_RADIUS_KM = 6371.0088

# 估算參數（假設值，僅供無金鑰／查無路線時的備援；待實測校準）
DETOUR_FACTOR: dict[str, float] = {
    "transit": 1.4,
    "driving": 1.3,
    "walking": 1.2,
    "bicycling": 1.2,
}
AVERAGE_SPEED_KMH: dict[str, float] = {  # 含等候、轉乘、市區壅塞的平均速度（公里/小時）
    "transit": 18.0,
    "driving": 25.0,
    "walking": 5.0,
    "bicycling": 15.0,
}


@dataclass
class CommuteResult:
    minutes: int  # 單趟通勤分鐘數（無條件進位；起終點相同為 0）
    source: Literal["google", "fallback"]
    distance_km: float | None = None  # 兩點直線（Haversine）距離（公里）
    mode: TravelMode = "transit"
    reason: str | None = None  # source="fallback" 時的原因


def _validate(point: LatLng, name: str) -> None:
    lat, lng = point
    if not -90.0 <= lat <= 90.0 or not -180.0 <= lng <= 180.0:
        raise ValueError(f"{name} 座標超出範圍（lat -90~90, lng -180~180）：{point}")


def _validate_mode(mode: str) -> None:
    if mode not in AVERAGE_SPEED_KMH:
        raise ValueError(f"不支援的交通模式 {mode!r}，可用：{sorted(AVERAGE_SPEED_KMH)}")


def haversine_km(origin: LatLng, destination: LatLng) -> float:
    """兩點球面直線距離（公里）。"""
    lat1, lng1 = map(math.radians, origin)
    lat2, lng2 = map(math.radians, destination)
    h = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lng2 - lng1) / 2) ** 2
    )
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(h))


def estimate_single_commute_minutes(
    origin: LatLng, destination: LatLng, mode: TravelMode = "transit"
) -> int:
    """估算單趟通勤分鐘數：ceil(直線距離 × 繞路係數 ÷ 平均速度 × 60)。

    起終點相同 → 0；否則至少 1 分鐘。
    """
    _validate(origin, "origin")
    _validate(destination, "destination")
    _validate_mode(mode)
    if origin == destination:
        return 0
    hours = haversine_km(origin, destination) * DETOUR_FACTOR[mode] / AVERAGE_SPEED_KMH[mode]
    return max(1, math.ceil(hours * 60))


def seconds_to_minutes(seconds: int | float) -> int:
    """秒數換算為分鐘（無條件進位）。真實 Google fetcher 回傳前用它換算。"""
    if seconds < 0:
        raise ValueError(f"seconds 不可為負數，收到 {seconds}")
    return math.ceil(seconds / 60)


def _default_api_key() -> str:
    """從後端設定讀取金鑰（延遲匯入，測試時可 monkeypatch 本函式）。"""
    from app.config import get_settings

    return get_settings().google_maps_api_key


_commute_cache: dict[tuple[tuple[float, float], tuple[float, float], TravelMode], int | None] = {}


def fetch_google_commute_minutes(
    origin: LatLng, destination: LatLng, mode: TravelMode, api_key: str
) -> int | None:
    """呼叫 Google Routes API 查詢單趟通勤分鐘數；查無路線回傳 None。"""
    cache_key = (_cache_key(origin), _cache_key(destination), mode)
    if cache_key in _commute_cache:
        return _commute_cache[cache_key]

    try:
        client = GoogleMapsClient(api_key)
        matrix = client.route_matrix([origin], [destination], mode=mode)
    except MapsError as exc:
        raise RuntimeError(f"Google Routes API 查詢失敗：{type(exc).__name__}") from None

    minutes = matrix[0][0] if matrix and matrix[0] else None
    _commute_cache[cache_key] = minutes
    return minutes


def monthly_commute_minutes(
    one_way_minutes: int,
    days_per_month: int = 22,
    round_trip: bool = True,
) -> int:
    """換算每月通勤分鐘數（預設每月 22 個通勤日、每日來回 2 趟）。"""
    if one_way_minutes < 0:
        raise ValueError(f"one_way_minutes 不可為負數：{one_way_minutes}")
    if days_per_month < 0:
        raise ValueError(f"days_per_month 不可為負數：{days_per_month}")
    if days_per_month == 0 or one_way_minutes == 0:
        return 0
    trips_per_day = 2 if round_trip else 1
    return one_way_minutes * trips_per_day * days_per_month


def monthly_commute_cost(
    one_way_minutes: int,
    cost_per_minute: float = 0.0,
    days_per_month: int = 22,
    round_trip: bool = True,
) -> float:
    """換算每月通勤成本（元/月），預設每分鐘 0.0（佔位）、每月 22 天、來回計費。"""
    if cost_per_minute < 0:
        raise ValueError(f"cost_per_minute 不可為負數：{cost_per_minute}")
    minutes = monthly_commute_minutes(
        one_way_minutes=one_way_minutes,
        days_per_month=days_per_month,
        round_trip=round_trip,
    )
    return round(minutes * cost_per_minute, 2)


def get_commute_time(
    origin: LatLng,
    destination: LatLng,
    mode: TravelMode = "transit",
    api_key: str | None = None,
    fetcher: CommuteFetcher | None = None,
) -> CommuteResult:
    """取得兩點單趟通勤時間。

    - 起終點相同 → 0 分鐘，不查詢。
    - api_key=None 時讀後端設定；空字串（或全空白）視為未設定 → 估算值（missing_api_key）。
    - fetcher 預設為 fetch_google_commute_minutes；測試可注入假 fetcher。
    - fetcher 回傳 None → no_route；回傳 ≤ 0 → invalid_duration；拋出例外 → api_error；
      預設 fetcher 尚未實作 → fetcher_not_implemented。以上皆退回估算值。
    """
    _validate(origin, "origin")
    _validate(destination, "destination")
    _validate_mode(mode)
    distance = round(haversine_km(origin, destination), 2)

    def _fallback(reason: str) -> CommuteResult:
        return CommuteResult(
            minutes=estimate_single_commute_minutes(origin, destination, mode),
            source="fallback",
            distance_km=distance,
            mode=mode,
            reason=reason,
        )

    if origin == destination:
        return CommuteResult(
            minutes=0, source="fallback", distance_km=0.0, mode=mode, reason="same_location"
        )

    resolved_key = api_key if api_key is not None else _default_api_key()
    if not resolved_key or not resolved_key.strip():
        return _fallback("missing_api_key")

    fetch = fetcher if fetcher is not None else fetch_google_commute_minutes
    try:
        minutes = fetch(origin, destination, mode, resolved_key)
    except NotImplementedError:
        return _fallback("fetcher_not_implemented")
    except Exception:  # 網路逾時、API 錯誤等一律退回估算；不回傳例外內容以免洩漏金鑰
        return _fallback("api_error")

    if minutes is None:
        return _fallback("no_route")
    if minutes <= 0:
        return _fallback("invalid_duration")
    return CommuteResult(
        minutes=math.ceil(minutes), source="google", distance_km=distance, mode=mode
        )