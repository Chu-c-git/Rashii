"""SupabaseRentalRepository：用 MockTransport 模擬 Supabase REST，不連網路。"""

import httpx
import pytest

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
                    "listing_id": 591001,
                    "kind": "獨立套房",
                    "lat": 25.0,
                    "lng": 121.55,
                    "area_ping": 8.0,
                }
            ],
            ("rental591", "listing_snapshots"): [
                {"price_twd_per_month": 16500, "status": "active", "crawled_at": "2026-11-01"}
            ],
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
    snapshot_params = next(p for s, t, p in calls if t == "listing_snapshots")
    assert snapshot_params["order"] == "crawled_at.desc" and snapshot_params["limit"] == "1"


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
