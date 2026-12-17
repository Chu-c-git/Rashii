"""Google_Maps_API：通勤時間 / 交通時間矩陣、地址轉座標。API key 只存在後端。

- 有設定 GOOGLE_MAPS_API_KEY：交通時間用 Google Routes API（computeRouteMatrix），
  地址轉座標用 Geocoding API；相同查詢會快取，不重複計費
- 沒有設定或 Google 查不到：退回「直線距離 × 繞路係數 ÷ 平均速度」的估算值
"""

import asyncio
import math
import threading
from collections import OrderedDict
from datetime import UTC, datetime
from typing import Literal

import httpx

from app.config import get_settings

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


# ---------- Google Maps ----------

ROUTES_URL = "https://routes.googleapis.com/distanceMatrix/v2:computeRouteMatrix"
GEOCODE_URL = "https://maps.googleapis.com/maps/api/geocode/json"
ROUTES_FIELD_MASK = "originIndex,destinationIndex,status,condition,duration"
ROUTES_TRAVEL_MODE: dict[TravelMode, str] = {
    "transit": "TRANSIT",
    "driving": "DRIVE",
    "walking": "WALK",
    "bicycling": "BICYCLE",
}
MAX_ELEMENTS = 625  # 每次請求的 起點數 × 終點數 上限
MAX_ELEMENTS_TRANSIT = 100  # 大眾運輸的上限比較小
GOOGLE_TIMEOUT_S = 15.0


class MapsError(RuntimeError):
    """Google Maps 查詢失敗（網路、金鑰或額度問題）。"""


def _waypoint(p: LatLng) -> dict:
    return {"waypoint": {"location": {"latLng": {"latitude": p[0], "longitude": p[1]}}}}


def _cache_key(p: LatLng) -> tuple[float, float]:
    return (round(p[0], 5), round(p[1], 5))  # 約 1 公尺，避免浮點誤差造成重複查詢


def duration_to_minutes(duration: str) -> int:
    """Routes API 的 duration（例如 "754s"）轉成分鐘（無條件進位）。"""
    return math.ceil(float(duration.rstrip("s")) / 60)


def parse_route_matrix(
    elements: list[dict], n_origins: int, n_destinations: int
) -> list[list[int | None]]:
    """computeRouteMatrix 的回傳 → 分鐘數矩陣；查不到路線的格子為 None。"""
    result: list[list[int | None]] = [[None] * n_destinations for _ in range(n_origins)]
    for el in elements:
        if el.get("status", {}).get("code"):  # 有錯誤碼就視為查不到
            continue
        if el.get("condition") != "ROUTE_EXISTS" or "duration" not in el:
            continue
        i, j = el.get("originIndex", 0), el.get("destinationIndex", 0)
        result[i][j] = duration_to_minutes(el["duration"])
    return result


def _usable_departure(departure_time: str | None, mode: TravelMode) -> str | None:
    """Google 只允許大眾運輸使用過去的出發時間；其他交通方式遇到過去時間就改用現在。"""
    if not departure_time or mode == "transit":
        return departure_time
    when = datetime.fromisoformat(departure_time)
    return departure_time if when > datetime.now(UTC) else None


# ---------- 路線幾何（給地圖畫線） ----------

DIRECTIONS_URL = "https://routes.googleapis.com/directions/v2:computeRoutes"
DIRECTIONS_FIELD_MASK = ",".join(
    [
        "routes.duration",
        "routes.distanceMeters",
        "routes.polyline.encodedPolyline",
        "routes.legs.steps.travelMode",
        "routes.legs.steps.polyline.encodedPolyline",
        "routes.legs.steps.transitDetails.transitLine.name",
        "routes.legs.steps.transitDetails.transitLine.nameShort",
        "routes.legs.steps.transitDetails.transitLine.color",
        "routes.legs.steps.transitDetails.transitLine.vehicle.type",
        "routes.legs.steps.transitDetails.stopDetails.departureStop.name",
        "routes.legs.steps.transitDetails.stopDetails.arrivalStop.name",
    ]
)
SEGMENT_KIND: dict[TravelMode, str] = {
    "transit": "transit",
    "driving": "drive",
    "walking": "walk",
    "bicycling": "bicycle",
}
GEOMETRY_CACHE_MAX_ENTRIES = 256  # 路線幾何快取上限（筆）


def decode_polyline(encoded: str) -> list[LatLng]:
    """解碼 Google encoded polyline（精度 1e-5）→ [(緯度, 經度), ...]。"""
    points: list[LatLng] = []
    index = lat = lng = 0
    while index < len(encoded):
        deltas = []
        for _ in range(2):  # 先緯度、再經度的差值
            shift = result = 0
            while True:
                byte = ord(encoded[index]) - 63
                index += 1
                result |= (byte & 0x1F) << shift
                shift += 5
                if byte < 0x20:
                    break
            deltas.append(~(result >> 1) if result & 1 else result >> 1)
        lat += deltas[0]
        lng += deltas[1]
        points.append((lat / 1e5, lng / 1e5))
    return points


def _path(polyline: dict | None) -> list[list[float]]:
    encoded = (polyline or {}).get("encodedPolyline")
    return [[la, ln] for la, ln in decode_polyline(encoded)] if encoded else []


def _segment(kind: str, path: list[list[float]], **extra) -> dict:
    return {
        "kind": kind,
        "path": path,
        "label": extra.get("label"),
        "vehicle": extra.get("vehicle"),
        "color": extra.get("color"),
        "from_stop": extra.get("from_stop"),
        "to_stop": extra.get("to_stop"),
    }


def _transit_segment(step: dict) -> dict:
    details = step.get("transitDetails") or {}
    line = details.get("transitLine") or {}
    stops = details.get("stopDetails") or {}
    color = line.get("color")
    return _segment(
        "transit",
        _path(step.get("polyline")),
        label=line.get("nameShort") or line.get("name"),
        vehicle=(line.get("vehicle") or {}).get("type"),
        color=color.lower() if isinstance(color, str) else None,
        from_stop=(stops.get("departureStop") or {}).get("name"),
        to_stop=(stops.get("arrivalStop") or {}).get("name"),
    )


def parse_route_geometry(data: dict, mode: TravelMode) -> dict | None:
    """computeRoutes 的回傳 → {minutes, distance_m, segments}；沒有路線回傳 None。

    大眾運輸依步驟切段（連續的步行合併成一段）；其他交通方式用整條路線的線形當單一段。
    """
    routes = data.get("routes") or []
    if not routes or "duration" not in routes[0]:
        return None
    route = routes[0]
    segments: list[dict] = []
    if mode == "transit":
        for leg in route.get("legs") or []:
            for step in leg.get("steps") or []:
                if step.get("travelMode") == "TRANSIT":
                    segments.append(_transit_segment(step))
                    continue
                path = _path(step.get("polyline"))
                if not path:
                    continue
                if segments and segments[-1]["kind"] == "walk":
                    segments[-1]["path"].extend(path)
                else:
                    segments.append(_segment("walk", path))
    if not segments:
        path = _path(route.get("polyline"))
        if path:
            segments.append(_segment(SEGMENT_KIND[mode], path))
    return {
        "minutes": duration_to_minutes(route["duration"]),
        "distance_m": int(route.get("distanceMeters", 0)),
        "segments": segments,
    }


def _location(p: LatLng) -> dict:
    return {"location": {"latLng": {"latitude": p[0], "longitude": p[1]}}}


class GoogleMapsClient:
    """Google Routes API 與 Geocoding API 的精簡客戶端（附記憶體快取）。"""

    def __init__(self, api_key: str, http: httpx.Client | None = None):
        self.api_key = api_key
        self.http = http or httpx.Client(timeout=GOOGLE_TIMEOUT_S)
        self._minutes: dict[tuple, int | None] = {}
        self._geocodes: dict[str, LatLng | None] = {}
        self._geometries: OrderedDict[tuple, dict | None] = OrderedDict()
        self._geometry_lock = threading.Lock()

    def route_matrix(
        self,
        origins: list[LatLng],
        destinations: list[LatLng],
        mode: TravelMode = "transit",
        departure_time: str | None = None,
    ) -> list[list[int | None]]:
        """分鐘數矩陣 result[i][j]；查不到路線的格子為 None。"""
        departure = _usable_departure(departure_time, mode)

        def key(o: LatLng, d: LatLng) -> tuple:
            return (_cache_key(o), _cache_key(d), mode, departure)

        missing_rows = [
            i
            for i, o in enumerate(origins)
            if any(key(o, d) not in self._minutes for d in destinations)
        ]
        limit = MAX_ELEMENTS_TRANSIT if mode == "transit" else MAX_ELEMENTS
        rows_per_request = max(1, limit // max(1, len(destinations)))
        for start in range(0, len(missing_rows), rows_per_request):
            rows = missing_rows[start : start + rows_per_request]
            batch = [origins[i] for i in rows]
            minutes = parse_route_matrix(
                self._request_matrix(batch, destinations, mode, departure),
                len(batch),
                len(destinations),
            )
            for r, origin in enumerate(batch):
                for j, dest in enumerate(destinations):
                    self._minutes[key(origin, dest)] = minutes[r][j]
        return [[self._minutes[key(o, d)] for d in destinations] for o in origins]

    def _request_matrix(
        self,
        origins: list[LatLng],
        destinations: list[LatLng],
        mode: TravelMode,
        departure_time: str | None,
    ) -> list[dict]:
        body: dict = {
            "origins": [_waypoint(o) for o in origins],
            "destinations": [_waypoint(d) for d in destinations],
            "travelMode": ROUTES_TRAVEL_MODE[mode],
            "languageCode": "zh-TW",
            "regionCode": "tw",
        }
        if departure_time:
            body["departureTime"] = departure_time
        headers = {"X-Goog-Api-Key": self.api_key, "X-Goog-FieldMask": ROUTES_FIELD_MASK}
        try:
            resp = self.http.post(ROUTES_URL, json=body, headers=headers)
        except httpx.HTTPError as exc:
            raise MapsError(f"Routes API 連線失敗：{exc}") from exc
        if resp.is_error:
            raise MapsError(f"Routes API 回傳 {resp.status_code}：{resp.text[:300]}")
        return resp.json()

    def route_geometry(
        self,
        origin: LatLng,
        destination: LatLng,
        mode: TravelMode = "transit",
        departure_time: str | None = None,
        arrival_time: str | None = None,
    ) -> dict | None:
        """單段路線的幾何；Google 查不到路線回傳 None，連線／金鑰問題丟 MapsError。

        大眾運輸可給 arrival_time 或 departure_time（二選一）；其他交通方式只能用出發時間。
        """
        if departure_time and arrival_time:
            raise ValueError("departure_time 與 arrival_time 只能擇一")
        if mode != "transit":
            arrival_time = None
        departure = _usable_departure(departure_time, mode)
        key = (_cache_key(origin), _cache_key(destination), mode, departure, arrival_time)
        with self._geometry_lock:
            if key in self._geometries:
                self._geometries.move_to_end(key)
                return self._geometries[key]
        body: dict = {
            "origin": _location(origin),
            "destination": _location(destination),
            "travelMode": ROUTES_TRAVEL_MODE[mode],
            "languageCode": "zh-TW",
            "regionCode": "tw",
        }
        if arrival_time:
            body["arrivalTime"] = arrival_time
        elif departure:
            body["departureTime"] = departure
        headers = {"X-Goog-Api-Key": self.api_key, "X-Goog-FieldMask": DIRECTIONS_FIELD_MASK}
        try:
            resp = self.http.post(DIRECTIONS_URL, json=body, headers=headers)
        except httpx.HTTPError as exc:
            raise MapsError(f"Routes API 連線失敗：{exc}") from exc
        if resp.is_error:
            raise MapsError(f"Routes API 回傳 {resp.status_code}：{resp.text[:300]}")
        result = parse_route_geometry(resp.json(), mode)
        with self._geometry_lock:
            self._geometries[key] = result
            while len(self._geometries) > GEOMETRY_CACHE_MAX_ENTRIES:
                self._geometries.popitem(last=False)
        return result

    def geocode(self, address: str) -> LatLng | None:
        """地址 → (緯度, 經度)；找不到回傳 None。"""
        address = address.strip()
        if address in self._geocodes:
            return self._geocodes[address]
        params = {"address": address, "key": self.api_key, "language": "zh-TW", "region": "tw"}
        try:
            resp = self.http.get(GEOCODE_URL, params=params)
        except httpx.HTTPError as exc:
            raise MapsError(f"Geocoding API 連線失敗：{exc}") from exc
        if resp.is_error:
            raise MapsError(f"Geocoding API 回傳 {resp.status_code}")
        data = resp.json()
        status = data.get("status")
        if status == "ZERO_RESULTS":
            result = None
        elif status == "OK":
            loc = data["results"][0]["geometry"]["location"]
            result = (float(loc["lat"]), float(loc["lng"]))
        else:
            raise MapsError(f"Geocoding API 狀態 {status}：{data.get('error_message', '')}")
        self._geocodes[address] = result
        return result


_client: GoogleMapsClient | None = None


def get_maps_client() -> GoogleMapsClient | None:
    """依 .env 的 GOOGLE_MAPS_API_KEY 建立（並重複使用）客戶端；沒有設定回傳 None。"""
    global _client
    key = get_settings().google_maps_api_key
    if not key:
        return None
    if _client is None or _client.api_key != key:
        _client = GoogleMapsClient(key)
    return _client


def travel_matrix(
    start: LatLng,
    stops: list[LatLng],
    mode: TravelMode = "transit",
    departure_time: str | None = None,
    client: GoogleMapsClient | None = None,
) -> list[list[int]]:
    """給 route_solver 用的方陣（節點 0 是出發點）：有金鑰用 Google，查不到的格子退回估算值。"""
    points = [start, *stops]
    client = client or get_maps_client()
    if client is None:
        return estimate_matrix(points, points, mode)
    try:
        google = client.route_matrix(points, points, mode, departure_time)
    except MapsError:
        return estimate_matrix(points, points, mode)
    return [
        [
            0
            if i == j
            else (google[i][j] if google[i][j] is not None else estimate_travel_minutes(a, b, mode))
            for j, b in enumerate(points)
        ]
        for i, a in enumerate(points)
    ]


async def distance_matrix(
    origins: list[LatLng],
    destinations: list[LatLng],
    mode: TravelMode = "transit",
) -> list[list[int]]:
    """回傳分鐘數矩陣 result[i][j]：有金鑰用 Google Routes API，否則（或查不到時）用估算值。"""
    client = get_maps_client()
    if client is None:
        return estimate_matrix(origins, destinations, mode)
    try:
        google = await asyncio.to_thread(client.route_matrix, origins, destinations, mode)
    except MapsError:
        return estimate_matrix(origins, destinations, mode)
    return [
        [
            m if m is not None else estimate_travel_minutes(o, d, mode)
            for d, m in zip(destinations, row, strict=True)
        ]
        for o, row in zip(origins, google, strict=True)
    ]
