"""Google Maps（Routes API、Geocoding API）客戶端的測試：用 MockTransport 模擬，不連網路。"""

import json

import httpx
import pytest

from app.tools.maps import (
    GoogleMapsClient,
    MapsError,
    _usable_departure,
    build_route_matrix,
    duration_to_minutes,
    estimate_travel_minutes,
    parse_route_matrix,
    travel_matrix,
)

JINGMEI_STATION = (24.9929, 121.5408)
NCCU = (24.9873, 121.5763)


def fake_routes(requests: list, minutes_for=lambda i, j: 10 * (i + 1) + j, missing=()):
    """模擬 computeRouteMatrix：回傳每個 (起點, 終點) 的時間；missing 裡的格子回傳查無路線。"""

    def handler(request: httpx.Request):
        body = json.loads(request.content)
        requests.append((request, body))
        elements = []
        for i in range(len(body["origins"])):
            for j in range(len(body["destinations"])):
                element = {"originIndex": i, "destinationIndex": j, "status": {}}
                if (i, j) in missing:
                    element["condition"] = "ROUTE_NOT_FOUND"
                else:
                    element["condition"] = "ROUTE_EXISTS"
                    element["duration"] = f"{minutes_for(i, j) * 60}s"
                elements.append(element)
        return httpx.Response(200, json=elements)

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_duration_string_rounds_up_to_minutes():
    assert duration_to_minutes("754s") == 13
    assert duration_to_minutes("60s") == 1
    assert duration_to_minutes("0s") == 0


def test_parse_route_matrix_marks_missing_routes_as_none():
    elements = [
        {"originIndex": 0, "destinationIndex": 1, "condition": "ROUTE_EXISTS", "duration": "120s"},
        {"originIndex": 1, "destinationIndex": 0, "condition": "ROUTE_NOT_FOUND"},
        {"originIndex": 1, "destinationIndex": 1, "status": {"code": 5}, "duration": "60s"},
    ]
    assert parse_route_matrix(elements, 2, 2) == [[None, 2], [None, None]]


def test_route_matrix_sends_key_field_mask_and_caches():
    requests: list = []
    client = GoogleMapsClient("test-key", fake_routes(requests))
    points = [JINGMEI_STATION, NCCU]
    first = client.route_matrix(points, points, "transit", "2026-11-28T13:00:00+08:00")
    assert first == [[10, 11], [20, 21]]
    request, body = requests[0]
    assert request.headers["X-Goog-Api-Key"] == "test-key"
    assert "status" in request.headers["X-Goog-FieldMask"]
    assert body["travelMode"] == "TRANSIT"
    assert body["departureTime"] == "2026-11-28T13:00:00+08:00"
    assert body["origins"][0]["waypoint"]["location"]["latLng"]["latitude"] == 24.9929

    again = client.route_matrix(points, points, "transit", "2026-11-28T13:00:00+08:00")
    assert again == first and len(requests) == 1  # 相同查詢走快取，不重複計費


def test_transit_requests_are_split_to_stay_under_100_elements():
    requests: list = []
    client = GoogleMapsClient("k", fake_routes(requests, minutes_for=lambda i, j: 5))
    points = [(25.0 + i / 1000, 121.5) for i in range(12)]  # 12 × 12 = 144 > 100
    client.route_matrix(points, points, "transit")
    assert len(requests) == 2
    assert all(len(b["origins"]) * len(b["destinations"]) <= 100 for _, b in requests)


def test_travel_matrix_fills_missing_routes_with_estimates():
    client = GoogleMapsClient("k", fake_routes([], missing={(1, 2)}))
    other = (24.99, 121.56)
    matrix = travel_matrix(JINGMEI_STATION, [NCCU, other], "walking", client=client)
    assert [matrix[i][i] for i in range(3)] == [0, 0, 0]
    assert matrix[0][1] == 11  # 來自 Google
    assert matrix[1][2] == estimate_travel_minutes(NCCU, other, "walking")  # 查不到 → 估算


def test_travel_matrix_falls_back_to_estimates_when_google_fails():
    def handler(request):
        return httpx.Response(403, json={"error": {"message": "API key not valid"}})

    client = GoogleMapsClient("bad", httpx.Client(transport=httpx.MockTransport(handler)))
    assert travel_matrix(JINGMEI_STATION, [NCCU], "transit", client=client) == build_route_matrix(
        JINGMEI_STATION, [NCCU], "transit"
    )


def test_travel_matrix_without_key_uses_estimates():
    assert travel_matrix(JINGMEI_STATION, [NCCU], "transit") == build_route_matrix(
        JINGMEI_STATION, [NCCU], "transit"
    )


def test_past_departure_is_only_kept_for_transit():
    past = "2020-01-01T10:00:00+08:00"
    assert _usable_departure(past, "transit") == past
    assert _usable_departure(past, "driving") is None
    assert _usable_departure(None, "driving") is None


def fake_geocode(calls: list, status="OK"):
    def handler(request: httpx.Request):
        calls.append(dict(request.url.params))
        if status == "OK":
            result = {"geometry": {"location": {"lat": 24.9873, "lng": 121.5763}}}
            return httpx.Response(200, json={"status": "OK", "results": [result]})
        return httpx.Response(200, json={"status": status, "results": []})

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_geocode_returns_lat_lng_and_caches():
    calls: list = []
    client = GoogleMapsClient("k", fake_geocode(calls))
    assert client.geocode("臺北市文山區指南路二段64號") == (24.9873, 121.5763)
    assert client.geocode("臺北市文山區指南路二段64號") == (24.9873, 121.5763)
    assert len(calls) == 1
    assert calls[0]["region"] == "tw" and calls[0]["key"] == "k"


def test_geocode_zero_results_is_none_and_errors_raise():
    assert GoogleMapsClient("k", fake_geocode([], "ZERO_RESULTS")).geocode("不存在的地址") is None
    with pytest.raises(MapsError):
        GoogleMapsClient("k", fake_geocode([], "REQUEST_DENIED")).geocode("某地址")
