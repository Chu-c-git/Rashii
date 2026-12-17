"""路線幾何：polyline 解碼、回應解析、客戶端快取與 /api/routes 端點。不連任何外部服務。"""

import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient

from app.api.route_paths import get_client
from app.main import app
from app.tools.maps import (
    GEOMETRY_CACHE_MAX_ENTRIES,
    GoogleMapsClient,
    MapsError,
    decode_polyline,
    parse_route_geometry,
)

GOOGLE_EXAMPLE = "_p~iF~ps|U_ulLnnqC_mqNvxq`@"
POLY_A = "_p~iF~ps|U_ulLnnqC"  # 兩個點
POLY_B = "_mqNvxq`@"  # 單點（相對 0,0 的偏移，只用來當不同的線形）
FUTURE = (datetime.now(UTC) + timedelta(days=3)).isoformat()


def test_decode_polyline_google_example():
    points = decode_polyline(GOOGLE_EXAMPLE)
    assert points == pytest.approx([(38.5, -120.2), (40.7, -120.95), (43.252, -126.453)])
    assert decode_polyline("") == []


def transit_response():
    def walk(poly):
        return {"travelMode": "WALK", "polyline": {"encodedPolyline": poly}}

    return {
        "routes": [
            {
                "duration": "1500s",
                "distanceMeters": 8200,
                "polyline": {"encodedPolyline": GOOGLE_EXAMPLE},
                "legs": [
                    {
                        "steps": [
                            walk(POLY_A),
                            walk(POLY_A),
                            {
                                "travelMode": "TRANSIT",
                                "polyline": {"encodedPolyline": POLY_A},
                                "transitDetails": {
                                    "transitLine": {
                                        "name": "文湖線",
                                        "nameShort": "棕線",
                                        "color": "#C48C31",
                                        "vehicle": {"type": "SUBWAY"},
                                    },
                                    "stopDetails": {
                                        "departureStop": {"name": "動物園"},
                                        "arrivalStop": {"name": "南港展覽館"},
                                    },
                                },
                            },
                            walk(POLY_A),
                        ]
                    }
                ],
            }
        ]
    }


def test_parse_transit_merges_walks_and_reads_line():
    leg = parse_route_geometry(transit_response(), "transit")
    assert leg["minutes"] == 25 and leg["distance_m"] == 8200
    kinds = [s["kind"] for s in leg["segments"]]
    assert kinds == ["walk", "transit", "walk"]
    assert len(leg["segments"][0]["path"]) == 4  # 兩段步行合併
    transit = leg["segments"][1]
    assert transit["label"] == "棕線" and transit["vehicle"] == "SUBWAY"
    assert transit["color"] == "#c48c31"
    assert (transit["from_stop"], transit["to_stop"]) == ("動物園", "南港展覽館")
    assert leg["segments"][0]["label"] is None


def test_parse_label_falls_back_to_name():
    data = transit_response()
    line = data["routes"][0]["legs"][0]["steps"][2]["transitDetails"]["transitLine"]
    del line["nameShort"]
    assert parse_route_geometry(data, "transit")["segments"][1]["label"] == "文湖線"


@pytest.mark.parametrize(
    ("mode", "kind"), [("driving", "drive"), ("walking", "walk"), ("bicycling", "bicycle")]
)
def test_parse_non_transit_uses_overall_polyline(mode, kind):
    leg = parse_route_geometry(transit_response(), mode)
    assert [s["kind"] for s in leg["segments"]] == [kind]
    assert len(leg["segments"][0]["path"]) == 3


def test_parse_no_route_returns_none():
    assert parse_route_geometry({}, "transit") is None
    assert parse_route_geometry({"routes": []}, "walking") is None


def make_client(handler):
    return GoogleMapsClient("secret-key", httpx.Client(transport=httpx.MockTransport(handler)))


def test_client_request_shape_transit_arrival():
    seen = []

    def handler(request):
        seen.append((request, json.loads(request.content)))
        return httpx.Response(200, json=transit_response())

    client = make_client(handler)
    client.route_geometry((25.0, 121.5), (25.1, 121.6), "transit", None, FUTURE)
    request, body = seen[0]
    assert str(request.url) == "https://routes.googleapis.com/directions/v2:computeRoutes"
    assert body["origin"] == {"location": {"latLng": {"latitude": 25.0, "longitude": 121.5}}}
    assert body["arrivalTime"] == FUTURE and "departureTime" not in body
    assert request.headers["X-Goog-Api-Key"] == "secret-key"
    assert "routes.polyline.encodedPolyline" in request.headers["X-Goog-FieldMask"]


def test_client_non_transit_never_sends_arrival_and_drops_past_departure():
    bodies = []

    def handler(request):
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json=transit_response())

    client = make_client(handler)
    client.route_geometry((25.0, 121.5), (25.1, 121.6), "driving", "2020-01-01T00:00:00Z")
    assert "arrivalTime" not in bodies[0] and "departureTime" not in bodies[0]
    client.route_geometry((25.0, 121.5), (25.3, 121.6), "driving", None, FUTURE)
    assert "arrivalTime" not in bodies[1] and "departureTime" not in bodies[1]
    client.route_geometry((25.0, 121.5), (25.2, 121.6), "driving", FUTURE)
    assert bodies[2]["departureTime"] == FUTURE


def test_client_rejects_both_times():
    client = make_client(lambda r: httpx.Response(200, json={}))
    with pytest.raises(ValueError):
        client.route_geometry((25.0, 121.5), (25.1, 121.6), "transit", FUTURE, FUTURE)


def test_client_caches_including_no_route_and_bounds_cache():
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(200, json={})

    client = make_client(handler)
    for _ in range(2):
        assert client.route_geometry((25.0, 121.5), (25.1, 121.6), "walking") is None
    assert len(calls) == 1
    for i in range(GEOMETRY_CACHE_MAX_ENTRIES + 5):
        client.route_geometry((25.0, 121.5), (26.0 + i / 1000, 121.6), "walking")
    assert len(client._geometries) == GEOMETRY_CACHE_MAX_ENTRIES


def test_client_http_error_raises_maps_error_and_is_not_cached():
    client = make_client(lambda r: httpx.Response(403, text="denied"))
    with pytest.raises(MapsError):
        client.route_geometry((25.0, 121.5), (25.1, 121.6), "walking")
    assert client._geometries == {}


# ---------- 端點 ----------


class FakeClient:
    def __init__(self, fail_on=None):
        self.calls = []
        self.fail_on = fail_on

    def route_geometry(self, origin, destination, mode, departure_time=None, arrival_time=None):
        self.calls.append((origin, destination, mode, departure_time, arrival_time))
        if origin == self.fail_on:
            raise MapsError("raw google error secret-key")
        if destination[0] > 50:
            return None
        return {"minutes": 7, "distance_m": 900, "segments": []}


@pytest.fixture
def api():
    holder = {"client": FakeClient()}
    app.dependency_overrides[get_client] = lambda: holder["client"]
    yield TestClient(app), holder
    app.dependency_overrides.pop(get_client, None)


def leg(o=(25.0, 121.5), d=(25.1, 121.6), **kw):
    return {"origin": list(o), "destination": list(d), **kw}


def test_endpoint_returns_legs_in_order_with_nulls(api):
    http, holder = api
    holder["client"] = FakeClient(fail_on=(25.5, 121.5))
    body = {
        "mode": "transit",
        "legs": [
            leg(arrival_time=FUTURE),
            leg((25.5, 121.5)),  # 查詢失敗
            leg((25.0, 121.5), (60.0, 121.5)),  # 查無路線
            leg((25.0, 121.5), (25.0, 121.5)),  # 同一點
        ],
    }
    resp = http.post("/api/routes", json=body)
    assert resp.status_code == 200
    legs = resp.json()["legs"]
    assert legs[0] == {"minutes": 7, "distance_m": 900, "segments": []}
    assert legs[1:] == [None, None, None]
    assert "secret-key" not in resp.text
    assert len(holder["client"].calls) == 3  # 同一點不呼叫 Google
    assert holder["client"].calls[0][4] == FUTURE


def test_endpoint_without_key_returns_all_null(api):
    http, holder = api
    holder["client"] = None
    resp = http.post("/api/routes", json={"mode": "walking", "legs": [leg(), leg()]})
    assert resp.status_code == 200 and resp.json() == {"legs": [None, None]}


@pytest.mark.parametrize(
    "body",
    [
        {"mode": "transit", "legs": []},
        {"mode": "transit", "legs": [leg()] * 11},
        {"mode": "boat", "legs": [leg()]},
        {"mode": "transit", "legs": [leg((95.0, 121.5))]},
        {"mode": "transit", "legs": [leg(d=(25.0, 181.0))]},
        {"mode": "transit", "legs": [{"origin": [25.0], "destination": [25.0, 121.0]}]},
        {"mode": "transit", "legs": [leg(departure_time=FUTURE, arrival_time=FUTURE)]},
        {"mode": "transit", "legs": [leg(departure_time="not-a-time")]},
    ],
)
def test_endpoint_validation_422(api, body):
    http, _ = api
    assert http.post("/api/routes", json=body).status_code == 422
