"""比較案例 API：欄位對應、驗證、重試、快取。不連任何外部服務。"""

import h3
import pytest
from fastapi.testclient import TestClient

from app.api import comparables
from app.api.comparables import get_repository
from app.data.repository import H3_RESOLUTION, RepositoryError
from app.main import app

PARAMS = {"lat": 25.0, "lng": 121.5}


def row(source="rental591", source_id="1", **kw):
    base = {
        "source": source, "source_id": source_id, "lat": 25.001, "lng": 121.501,
        "distance_m": 150.4, "address": "x", "room_type": "獨立套房",
        "rent_twd_per_month": 15000.0, "area_ping": 8.5, "floor": 3, "total_floors": 5,
        "building_type": "電梯大樓", "building_age_years": 10.0,
        "event_date": "2026-05-12", "is_social_housing": False,
    }  # fmt: skip
    return {**base, **kw}


class FakeRepo:
    def __init__(self, rows=None, fail_times=0):
        self.rows = rows or []
        self.fail_times = fail_times
        self.calls = []

    def find_comparables(self, lat, lng, radius_m, months, room_type=None, **kw):
        self.calls.append((lat, lng, radius_m, months, room_type, kw))
        if len(self.calls) <= self.fail_times:
            raise RepositoryError("statement timeout secret-db-detail")
        return self.rows


@pytest.fixture(autouse=True)
def clean():
    comparables.clear_cache()
    yield
    comparables.clear_cache()
    app.dependency_overrides.clear()


def use(repo):
    app.dependency_overrides[get_repository] = lambda: repo
    return TestClient(app)


def test_maps_all_three_sources():
    repo = FakeRepo(
        [
            row("rental591", "1"),
            row("rental591_history", "2", event_date="2025-03-01"),
            row("lvr", "3", building_type=None, area_ping=None, floor=None),
        ]
    )
    res = use(repo).get("/api/comparables", params=PARAMS)
    assert res.status_code == 200
    body = res.json()
    assert body["center"] == [25.0, 121.5]
    assert body["h3_resolution"] == H3_RESOLUTION == 10
    a, b, c = body["items"]
    assert a["id"] == "rental591:1" and a["source"] == "591" and a["price_kind"] == "刊登價"
    assert a["date_precision"] == "day" and a["rent_ntd"] == 15000
    assert a["h3"] == h3.latlng_to_cell(25.001, 121.501, 10)
    assert a["building_type"] == "電梯大樓" and a["distance_m"] == 150.4
    assert b["id"] == "rental591_history:2" and b["source"] == "591"
    assert b["price_kind"] == "刊登價" and b["date_precision"] == "month"
    assert c["source"] == "實價登錄" and c["price_kind"] == "成交價"
    assert c["date_precision"] == "day"
    assert c["building_type"] is None and c["area_ping"] is None and c["floor"] is None


def test_passes_params_rounded_and_excludes_social_housing():
    repo = FakeRepo()
    use(repo).get(
        "/api/comparables",
        params={
            "lat": 25.00004,
            "lng": 121.50006,
            "radius_m": 300,
            "months": 6,
            "room_type": "雅房",
        },
    )
    lat, lng, radius, months, room_type, kw = repo.calls[0]
    assert (lat, lng, radius, months, room_type) == (25.0, 121.5001, 300, 6, "雅房")
    assert not kw.get("include_social_housing", False)


@pytest.mark.parametrize(
    "bad",
    [
        {"lat": 91, "lng": 0},
        {"lat": 0, "lng": 181},
        {"lat": 0, "lng": 0, "radius_m": 99},
        {"lat": 0, "lng": 0, "radius_m": 1501},
        {"lat": 0, "lng": 0, "months": 0},
        {"lat": 0, "lng": 0, "months": 37},
        {"lat": 0, "lng": 0, "room_type": "豪宅"},
        {"lng": 0},
    ],
)
def test_validation_422(bad):
    assert use(FakeRepo()).get("/api/comparables", params=bad).status_code == 422


def test_retry_succeeds_on_second_attempt():
    repo = FakeRepo([row()], fail_times=1)
    res = use(repo).get("/api/comparables", params=PARAMS)
    assert res.status_code == 200 and len(res.json()["items"]) == 1
    assert len(repo.calls) == 2


def test_503_after_two_failures_without_leak():
    repo = FakeRepo(fail_times=5)
    res = use(repo).get("/api/comparables", params=PARAMS)
    assert res.status_code == 503
    assert "secret-db-detail" not in res.text and "timeout" not in res.text
    assert len(repo.calls) == 2


def test_503_when_not_configured():
    res = use(None).get("/api/comparables", params=PARAMS)
    assert res.status_code == 503
    assert "尚未設定" in res.json()["detail"]


def test_cache_hit_skips_query():
    repo = FakeRepo([row()])
    client = use(repo)
    first = client.get("/api/comparables", params=PARAMS).json()
    second = client.get("/api/comparables", params={"lat": 25.00001, "lng": 121.50001}).json()
    assert first == second
    assert len(repo.calls) == 1


def test_failure_not_cached():
    repo = FakeRepo([row()], fail_times=2)
    client = use(repo)
    assert client.get("/api/comparables", params=PARAMS).status_code == 503
    assert client.get("/api/comparables", params=PARAMS).status_code == 200
    assert len(repo.calls) == 3


def test_ttl_expiry(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(comparables, "_clock", lambda: now[0])
    repo = FakeRepo([row()])
    client = use(repo)
    client.get("/api/comparables", params=PARAMS)
    now[0] += comparables.CACHE_TTL_SECONDS - 1
    client.get("/api/comparables", params=PARAMS)
    assert len(repo.calls) == 1
    now[0] += 2
    client.get("/api/comparables", params=PARAMS)
    assert len(repo.calls) == 2


def test_cache_is_bounded(monkeypatch):
    monkeypatch.setattr(comparables, "CACHE_MAX_ENTRIES", 2)
    client = use(FakeRepo())
    for i in range(4):
        client.get("/api/comparables", params={"lat": 25 + i * 0.01, "lng": 121.5})
    assert len(comparables._cache) == 2
