"""SupabaseRentalRepository：用 MockTransport 模擬 Supabase REST，不連網路。"""

import math
from datetime import date

import h3
import httpx
import pytest

from app.data import repository
from app.data.repository import RepositoryError, SupabaseRentalRepository


def make_repo(routes: dict, calls: list):
    """routes：{(schema, table): 回傳的列或 callable(params) -> 列}。"""

    def handler(request: httpx.Request):
        schema = request.headers["Accept-Profile"]
        table = request.url.path.rsplit("/", 1)[-1]
        params = dict(request.url.params)
        calls.append((schema, table, params))
        assert request.headers["apikey"] == "test-key"
        rows = routes.get((schema, table), [])
        return httpx.Response(200, json=rows(params) if callable(rows) else rows)

    http = httpx.Client(transport=httpx.MockTransport(handler))
    return SupabaseRentalRepository("https://example.supabase.co/", "test-key", http)


def test_get_listing_combines_listing_snapshot_and_room_type():
    calls: list = []
    repo = make_repo(
        {
            ("rental591", "listings"): [
                {
                    "listing_id": 7,  # 內部流水號，刻意與 591 編號不同
                    "post_id": 591001,
                    "kind": "獨立套房",
                    "lat": 25.0,
                    "lng": 121.55,
                    "area_ping": 8.0,
                }
            ],
            ("rental591", "listing_snapshots"): lambda p: (
                [{"price_twd_per_month": 16500, "status": "active", "crawled_at": "2026-11-01"}]
                if p["listing_id"] == "eq.7"
                else []
            ),
            ("stats", "room_type_map"): [{"room_type": "獨立套房"}],
        },  # fmt: skip
        calls,
    )
    info = repo.get_listing("591001")
    assert info == {
        "listing_id": "591001",
        "lat": 25.0,
        "lng": 121.55,
        "room_type": "獨立套房",
        "area_ping": 8.0,
        "rent_twd_per_month": 16500,
        "status": "active",
    }
    listing_params = next(p for s, t, p in calls if t == "listings")
    assert listing_params["post_id"] == "eq.591001" and "listing_id" not in listing_params
    snapshot_params = next(p for s, t, p in calls if t == "listing_snapshots")
    assert snapshot_params["listing_id"] == "eq.7"
    assert snapshot_params["order"] == "crawled_at.desc" and snapshot_params["limit"] == "1"


def test_get_listing_skips_ids_that_are_not_591_numbers():
    calls: list = []
    assert make_repo({}, calls).get_listing("this-listing") is None
    assert calls == []  # 不送出查詢，避免資料庫回傳型別錯誤


def test_get_listing_accepts_591_id_with_r_prefix():
    calls: list = []
    make_repo({}, calls).get_listing("R108")
    assert calls[0][2]["post_id"] == "eq.108"


def test_get_listing_returns_none_when_not_found():
    assert make_repo({}, []).get_listing("nope") is None


def test_area_rent_uses_h3_cell_when_enough_samples():
    calls: list = []
    repo = make_repo(
        {
            ("stats", "rent_monthly_h3"): [
                {"month": "2026-10-01", "n": 2, "median_rent_twd_per_month": 99999},
                {"month": "2026-09-01", "n": 7, "median_rent_twd_per_month": 17500},
            ]
        },
        calls,
    )
    area = repo.area_median_rent(25.0, 121.55, "獨立套房")
    # 最新月份只有 2 筆，樣本不足，改用前一個月
    assert area == {
        "level": "h3",
        "month": "2026-09-01",
        "n": 7,
        "median_rent_twd_per_month": 17500,
    }
    assert calls[0][2]["room_type"] == "eq.獨立套房"


def test_area_rent_falls_back_to_village():
    repo = make_repo(
        {
            ("stats", "rent_monthly_h3"): [],
            ("geo", "h3_r10"): [{"village_code": "63000010001"}],
            ("stats", "rent_monthly_village"): [
                {"month": "2026-10-01", "n": 25, "median_rent_twd_per_month": 16000}
            ],
        },
        [],
    )
    area = repo.area_median_rent(25.0, 121.55, "獨立套房")
    assert area["level"] == "village" and area["median_rent_twd_per_month"] == 16000


def test_http_error_raises_repository_error():
    def handler(request):
        return httpx.Response(401, json={"message": "Invalid API key"})

    repo = SupabaseRentalRepository(
        "https://example.supabase.co", "bad", httpx.Client(transport=httpx.MockTransport(handler))
    )
    with pytest.raises(RepositoryError, match="401"):
        repo.get_listing("1")


LAT, LNG = 24.9886, 121.5765


def _comparable(source_id: str, dlat: float = 0.0, source: str = "rental591_history") -> dict:
    """dlat 每 0.001 度約 111 公尺。"""
    return {
        "source": source,
        "source_id": source_id,
        "lat": LAT + dlat,
        "lng": LNG,
        "rent_twd_per_month": 15000,
    }


def test_find_comparables_filters_by_distance_and_sorts():
    rows = [_comparable("far", 0.01), _comparable("mid", 0.003), _comparable("near", 0.001)]
    repo = make_repo({("stats", "rent_comparables"): rows}, [])
    found = repo.find_comparables(LAT, LNG, radius_m=500, months=12)
    assert [r["source_id"] for r in found] == ["near", "mid"]
    assert found[0]["distance_m"] == pytest.approx(111, abs=1)


def test_find_comparables_query_params(monkeypatch):
    monkeypatch.setattr(repository, "_months_ago", lambda months: date(2025, 12, 1))
    calls: list = []
    repo = make_repo({}, calls)
    assert repo.find_comparables(LAT, LNG, 500, 12, "獨立套房") == []
    params = calls[0][2]
    assert params["room_type"] == "eq.獨立套房"
    assert params["event_date"] == "gte.2025-12-01"
    assert params["is_social_housing"] == "is.false"  # 預設排除社會住宅

    repo.find_comparables(LAT, LNG, 500, 12, include_social_housing=True)
    assert "is_social_housing" not in calls[1][2]
    assert "room_type" not in calls[1][2]


@pytest.mark.parametrize("radius_m", [50, 150, 500, 800])
def test_find_comparables_cells_cover_whole_radius(radius_m):
    calls: list = []
    make_repo({}, calls).find_comparables(LAT, LNG, radius_m, 12)
    cells = set(calls[0][2]["h3_r10"].removeprefix("in.(").removesuffix(")").split(","))
    # 圓周上每 5 度取一點，所在網格都必須在查詢範圍內
    for deg in range(0, 360, 5):
        dy = radius_m * math.sin(math.radians(deg)) / 111_195
        dx = radius_m * math.cos(math.radians(deg)) / 100_790
        assert h3.latlng_to_cell(LAT + dy, LNG + dx, 10) in cells


def test_find_comparables_excludes_the_listing_itself():
    rows = [
        _comparable("123", source="rental591"),
        _comparable("123", source="lvr"),
        _comparable("456"),
    ]
    repo = make_repo({("stats", "rent_comparables"): rows}, [])
    found = repo.find_comparables(LAT, LNG, 500, 12, exclude_591_id="123")
    assert [(r["source"], r["source_id"]) for r in found] == [
        ("lvr", "123"),
        ("rental591_history", "456"),
    ]


def test_find_comparables_excludes_listing_given_with_r_prefix():
    """回歸：Listing.source_id 帶 R 前綴（R123），資料庫存 123，仍須排除自己。"""
    rows = [_comparable("123", source="rental591"), _comparable("456")]
    repo = make_repo({("stats", "rent_comparables"): rows}, [])
    found = repo.find_comparables(LAT, LNG, 500, 12, exclude_591_id="R123")
    assert [r["source_id"] for r in found] == ["456"]


def test_find_comparables_reads_every_page():
    rows = [_comparable(str(i)) for i in range(2300)]

    def page(params):
        start = int(params["offset"])
        return rows[start : start + int(params["limit"])]

    calls: list = []
    repo = make_repo({("stats", "rent_comparables"): page}, calls)
    assert len(repo.find_comparables(LAT, LNG, 500, 12)) == 2300
    assert len(calls) == 3


def test_months_ago_is_first_day_of_month():
    day = repository._months_ago(12)
    today = repository.datetime.now(repository.TAIPEI_TZ)
    assert (day.year, day.month, day.day) == (today.year - 1, today.month, 1)
