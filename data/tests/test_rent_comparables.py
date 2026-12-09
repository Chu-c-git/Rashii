"""etl.rent.comparables 與 build_comparables 的單元測試（不連網）。"""

import json
from datetime import UTC, date, datetime

import h3
import pytest

from etl.rent import aggregate, build_comparables
from etl.rent.comparables import (
    TABLE_COLUMNS,
    history_to_comparables,
    listings_to_comparables,
    lvr_to_comparables,
    parse_floor,
)
from etl.rent.comparables import build_comparables as build

LAT, LNG = 24.9886, 121.5765  # 文山區附近
MAP_ROWS = [
    {"source": "rental591", "source_value": "獨立套房", "room_type": "獨立套房"},
    {"source": "rental591", "source_value": "車位", "room_type": None},
    {"source": "lvr", "source_value": "整棟(戶)出租", "room_type": "整層住家"},
]


def _listing(**kw):
    base = {
        "post_id": 22261937,
        "kind": "獨立套房",
        "address": "文山區興隆路四段105巷",
        "lat": LAT,
        "lng": LNG,
        "area_ping": 9.57,
        "floor": 3,
        "total_floors": 7,
        "building_type": "電梯大樓",
        "building_age_years": None,
        "latest_price_twd_per_month": 20000,
        "last_seen_at": "2026-11-05T06:04:30+00:00",
    }
    return {**base, **kw}


def test_listing_mapping():
    valid, _ = build(listings_to_comparables([_listing()]), MAP_ROWS)
    assert list(valid.columns) == TABLE_COLUMNS
    r = valid.iloc[0]
    assert r["source"] == "rental591"
    assert r["source_id"] == "22261937"
    assert r["h3_r10"] == h3.latlng_to_cell(LAT, LNG, 10)
    assert r["room_type"] == "獨立套房"
    assert r["rent_twd_per_month"] == 20000
    assert r["event_date"] == date(2026, 11, 5)


def test_event_date_uses_taipei_time():
    # UTC 10/31 17:00 = 台北 11/1 01:00
    df = listings_to_comparables([_listing(last_seen_at="2026-10-31T17:00:00+00:00")])
    assert df.iloc[0]["event_date"] == date(2026, 11, 1)


def test_drops_are_counted():
    rows = [
        _listing(),
        _listing(post_id=2, kind="車位"),
        _listing(post_id=3, kind="店面"),
        _listing(post_id=4, lat=None, lng=None),
        _listing(post_id=5, latest_price_twd_per_month=None),
    ]
    valid, drops = build(listings_to_comparables(rows), MAP_ROWS)
    assert list(valid["source_id"]) == ["22261937"]
    assert drops["room_type_excluded"] == 1
    assert drops["room_type_unmapped"] == 1
    assert drops["h3_missing"] == 1
    assert drops["rent_missing"] == 1


def test_json_rows_keep_integer_floor_and_null():
    # 一筆有樓層、一筆沒有：整數不可變成 3.0，空值要輸出 null 而不是 NaN
    rows = [_listing(), _listing(post_id=2, floor=None, building_type="")]
    valid, _ = build(listings_to_comparables(rows), MAP_ROWS)
    out = aggregate.to_json_rows(valid, datetime(2026, 12, 3, tzinfo=UTC))
    json.dumps(out, allow_nan=False)
    assert type(out[0]["floor"]) is int
    assert out[1]["floor"] is None
    assert out[1]["building_type"] is None
    assert out[0]["event_date"] == "2026-11-05"


def _history(**kw):
    base = {
        "listing_key": "100",
        "max_listing_id": 100,
        "period": "2026-09-01",
        "lat": LAT,
        "lng": LNG,
        "h3_r10": h3.latlng_to_cell(LAT, LNG, 10),
        "rent_monthly": 15000,
        "area_ping": 8.0,
        "floor": 4,
        "total_floors": 5,
        "building_type_label": "透天",
        "listing_type_label": "獨立套房",
    }
    return {**base, **kw}


@pytest.mark.parametrize("reverse", [False, True])
def test_history_keeps_latest_month_only(reverse):
    rows = [_history(), _history(period="2026-10-01", rent_monthly=16000)]
    df, drops = history_to_comparables(rows[::-1] if reverse else rows, set())
    assert len(df) == 1
    assert df.iloc[0]["rent_twd_per_month"] == 16000
    assert df.iloc[0]["event_date"] == date(2026, 10, 1)
    assert df.iloc[0]["building_type"] == "透天厝"
    assert drops == {"older_month": 1, "in_live_crawl": 0}


def test_history_skips_listings_already_crawled():
    # 200 重新刊登後變成 250，爬蟲抓到的是 250
    rows = [
        _history(),
        _history(listing_key="200", max_listing_id=250),
        _history(listing_key="300", max_listing_id=300),
    ]
    df, drops = history_to_comparables(rows, {"100", "250"})
    assert list(df["source_id"]) == ["300"]
    assert drops["in_live_crawl"] == 2


ADDRESS = {
    "addr_id": "a1",
    "address_norm": "臺北市文山區木柵路一段1號",
    "lat": LAT,
    "lng": LNG,
    "h3_r10": h3.latlng_to_cell(LAT, LNG, 10),
}


def _rental(**kw):
    base = {
        "serial_no": "S1",
        "addr_id": "a1",
        "rent_date": "2026-07-01",
        "floor_raw": "十二層",
        "total_floors": 14,
        "building_type": "住宅大樓(11層含以上有電梯)",
        "build_complete_date": "2006-07-01",
        "building_area_m2": 100,
        "building_count": 1,
        "parking_count": 0,
        "rent_total_ntd": 30000,
        "rental_type": "整棟(戶)出租",
        "rental_service": None,
        "note": None,
    }
    return {**base, **kw}


def test_lvr_mapping():
    df, _ = lvr_to_comparables([_rental()], [ADDRESS])
    valid, _ = build(df, MAP_ROWS)
    r = valid.iloc[0]
    assert (r["source"], r["source_id"]) == ("lvr", "S1")
    assert r["h3_r10"] == ADDRESS["h3_r10"]
    assert r["room_type"] == "整層住家"
    assert r["area_ping"] == 30.25
    assert r["floor"] == 12
    assert r["building_type"] == "電梯大樓"
    assert r["building_age_years"] == 20.0
    assert r["event_date"] == date(2026, 7, 1)
    assert not r["is_social_housing"]


def test_lvr_drops_non_market_and_flags_social_housing():
    rows = [
        _rental(serial_no="P", parking_count=1),
        _rental(serial_no="B", building_count=2),
        _rental(serial_no="R", note="親友、員工、共有人或其他特殊關係間之租賃；"),
        _rental(serial_no="M", rental_service="一般包租"),
        _rental(serial_no="D", note="承租方當員工宿舍使用。"),
        _rental(serial_no="H", rental_service="社會住宅代管"),
        _rental(serial_no="X", addr_id="未定位"),
    ]
    df, drops = lvr_to_comparables(rows, [ADDRESS])
    assert drops == {
        "with_parking": 1,
        "multiple_buildings": 1,
        "special_relation": 1,
        "master_lease": 1,
    }
    valid, more = build(df, MAP_ROWS)
    assert dict(zip(valid["source_id"], valid["is_social_housing"], strict=True)) == {
        "D": False,
        "H": True,
    }
    assert more["h3_missing"] == 1


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("一層", 1),
        ("十層", 10),
        ("十二層", 12),
        ("二十層", 20),
        ("二十一層", 21),
        ("地下一層", -1),
        ("地下層", -1),
        ("全", None),
        ("層", None),
        ("二層、三層", None),
        ("見其他登記事項", None),
        (None, None),
    ],
)
def test_parse_floor(raw, expected):
    assert parse_floor(raw) == expected


def test_months_before_crosses_year():
    assert build_comparables.months_before(date(2026, 12, 3), 24) == date(2024, 12, 1)
    assert build_comparables.months_before(date(2026, 1, 31), 1) == date(2025, 12, 1)


class FakeClient:
    """記錄寫入動作的假客戶端；歷史資料只在 2026-09 有一筆。"""

    def __init__(self, listings):
        self.tables = {
            "listings": listings,
            "room_type_map": MAP_ROWS,
            "rental": [_rental()],
            "address": [ADDRESS],
        }
        self.calls = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass

    def select(self, schema, table, select="*", filters=None, order=None):
        if table == "listing_month_v":
            return iter([_history()] if filters["period"] == "eq.2026-09-01" else [])
        return iter(self.tables[table])

    def upsert(self, schema, table, rows, on_conflict, **kw):
        self.calls.append(("upsert", table, rows))

    def delete(self, schema, table, filters):
        self.calls.append(("delete", table, filters))


def _run(monkeypatch, listings, dry_run):
    client = FakeClient(listings)
    monkeypatch.setattr(build_comparables, "SupabaseRest", lambda: client)
    # 固定範圍，測試結果不隨執行日期改變
    monkeypatch.setattr(build_comparables, "months_before", lambda today, months: date(2026, 9, 1))
    build_comparables.run(dry_run)
    return client.calls


def test_run_upserts_then_deletes_only_stale_rows(monkeypatch):
    calls = _run(monkeypatch, [_listing()], dry_run=False)
    assert [c[0] for c in calls] == ["upsert", "delete"] * 3
    for source, upsert, delete in zip(
        ["rental591", "rental591_history", "lvr"], calls[::2], calls[1::2], strict=True
    ):
        assert {r["source"] for r in upsert[2]} == {source}
        stamp = upsert[2][0]["computed_at"]
        assert delete[2] == {"source": f"eq.{source}", "computed_at": f"lt.{stamp}"}


def test_dry_run_writes_nothing(monkeypatch):
    assert _run(monkeypatch, [_listing(), _listing(post_id=2, kind="店面")], dry_run=True) == []


def test_run_writes_nothing_when_any_source_is_empty(monkeypatch):
    client = FakeClient([])
    monkeypatch.setattr(build_comparables, "SupabaseRest", lambda: client)
    with pytest.raises(RuntimeError, match="rental591 沒有任何有效紀錄"):
        build_comparables.run(dry_run=False)
    assert client.calls == []


def test_listings_to_comparables_treats_zero_coords_as_missing():
    df = comparables.listings_to_comparables([_listing(post_id=10, lat=0.0, lng=0.0)])
    assert df.iloc[0]["h3_r10"] is None
