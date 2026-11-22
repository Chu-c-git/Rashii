"""etl.rent.sources 的單元測試（不連網）。"""

from datetime import date

import h3
import pandas as pd

from etl.rent.sources import (
    RECORD_COLUMNS,
    history_to_records,
    live_to_records,
    month_range,
)

LAT, LNG = 24.9886, 121.5765  # 文山區附近


def _hist_row(**kw):
    base = {
        "listing_key": "k1",
        "period": "2024-03-01",
        "listing_type": 1,
        "listing_type_label": "獨立套房",
        "rent_monthly": 12000,
        "area_ping": 8.5,
        "h3_r10": "8a4ba0a4a6d7fff",
        "coord_flag": None,
        "quality_flag": None,
        "rent_status": "ok",
    }
    return {**base, **kw}


# ---------------------------------------------------------------------------
# 歷史資料
# ---------------------------------------------------------------------------
def test_history_mapping():
    df = history_to_records([_hist_row()])
    assert list(df.columns) == RECORD_COLUMNS
    r = df.iloc[0]
    assert r["record_id"] == "k1|2024-03-01"
    assert r["source"] == "rental591_history"
    assert r["map_source"] == "rental591"
    assert r["room_type_raw"] == "獨立套房"
    assert r["month"] == date(2024, 3, 1)
    assert r["h3_r10"] == "8a4ba0a4a6d7fff"
    assert r["rent_twd_per_month"] == 12000.0
    assert r["area_ping"] == 8.5


def test_history_drops_null_h3_and_keeps_flags():
    rows = [
        _hist_row(listing_key="a", quality_flag="rent_outlier", rent_status="suspect"),
        _hist_row(listing_key="b", h3_r10=None, coord_flag="missing"),
        _hist_row(listing_key="c", h3_r10=None, coord_flag="outside_taipei"),
        _hist_row(listing_key="d", h3_r10=None, coord_flag="missing"),
        _hist_row(listing_key="e", period="2024-04-01", listing_type_label=None, area_ping=None),
    ]
    df = history_to_records(pd.DataFrame(rows))
    assert sorted(df["record_id"]) == ["a|2024-03-01", "e|2024-04-01"]
    e = df.set_index("record_id").loc["e|2024-04-01"]
    assert e["room_type_raw"] is None
    assert pd.isna(e["area_ping"])
    stats = df.attrs["stats"]
    assert stats["input_rows"] == 5
    assert stats["output_rows"] == 2
    assert stats["dropped_null_h3_by_coord_flag"] == {"missing": 2, "outside_taipei": 1}
    assert stats["quality_flag_by_month"] == {
        "2024-03-01": {"rent_outlier": 1},
        "2024-04-01": {"(null)": 1},
    }
    assert stats["rent_status_counts"] == {"suspect": 1, "ok": 1}


def test_history_empty():
    df = history_to_records([])
    assert list(df.columns) == RECORD_COLUMNS
    assert len(df) == 0


# ---------------------------------------------------------------------------
# 即時爬蟲
# ---------------------------------------------------------------------------
def _listing(lid, first, last, delisted=None, **kw):
    base = {
        "listing_id": lid,
        "kind": "整層住家",
        "lat": LAT,
        "lng": LNG,
        "area_ping": 20.0,
        "first_seen_at": first,
        "last_seen_at": last,
        "delisted_at": delisted,
    }
    return {**base, **kw}


def _snap(sid, lid, price, crawled, status="active"):
    return {
        "snapshot_id": sid,
        "listing_id": lid,
        "price_twd_per_month": price,
        "status": status,
        "crawled_at": crawled,
    }


def test_month_range():
    assert month_range(date(2025, 11, 1), date(2026, 2, 1)) == [
        date(2025, 11, 1),
        date(2025, 12, 1),
        date(2026, 1, 1),
        date(2026, 2, 1),
    ]
    assert month_range(date(2026, 2, 1), date(2026, 1, 1)) == [date(2026, 2, 1)]


def test_live_month_expansion_and_delisted():
    listings = [
        # 仍上架：2026-09 ~ last_seen 2026-11
        _listing(1, "2026-09-10T02:00:00+00:00", "2026-11-05T02:00:00+00:00"),
        # 已下架：以 delisted_at（2026-10）為結束月，不看 last_seen_at
        _listing(
            2,
            "2026-08-20T02:00:00+00:00",
            "2026-12-01T02:00:00+00:00",
            delisted="2026-10-03T02:00:00+00:00",
            kind="雅房",
        ),
    ]
    snaps = [
        _snap(10, 1, 30000, "2026-09-10T02:00:00+00:00"),
        _snap(20, 2, 8000, "2026-08-20T02:00:00+00:00"),
    ]
    df = live_to_records(listings, snaps)
    assert list(df.columns) == RECORD_COLUMNS
    assert sorted(df["record_id"]) == [
        "1|2026-09-01",
        "1|2026-10-01",
        "1|2026-11-01",
        "2|2026-08-01",
        "2|2026-09-01",
        "2|2026-10-01",
    ]
    r = df.set_index("record_id").loc["2|2026-09-01"]
    assert r["source"] == "rental591"
    assert r["map_source"] == "rental591"
    assert r["room_type_raw"] == "雅房"
    assert r["month"] == date(2026, 9, 1)
    assert r["h3_r10"] == h3.latlng_to_cell(LAT, LNG, 10)
    assert r["rent_twd_per_month"] == 8000.0
    assert r["area_ping"] == 20.0


def test_live_price_as_of_month_end():
    listings = [_listing(1, "2026-01-05T00:00:00+00:00", "2026-04-10T00:00:00+00:00")]
    snaps = [
        # 刻意打亂順序，確認會先排序
        _snap(3, 1, 11000, "2026-03-20T00:00:00+00:00"),
        _snap(1, 1, 10000, "2026-01-05T00:00:00+00:00"),
        _snap(2, 1, 10500, "2026-01-25T00:00:00+00:00"),
    ]
    df = live_to_records(listings, snaps).set_index("record_id")
    assert df.loc["1|2026-01-01", "rent_twd_per_month"] == 10500.0  # 1 月最後一筆
    assert df.loc["1|2026-02-01", "rent_twd_per_month"] == 10500.0  # 2 月無變動，沿用
    assert df.loc["1|2026-03-01", "rent_twd_per_month"] == 11000.0
    assert df.loc["1|2026-04-01", "rent_twd_per_month"] == 11000.0


def test_live_falls_back_to_earliest_snapshot():
    # 第一筆 snapshot 晚於第一個月月底（理論上不應發生）→ 用最早一筆
    listings = [_listing(1, "2026-01-30T00:00:00+00:00", "2026-02-10T00:00:00+00:00")]
    snaps = [_snap(1, 1, 9000, "2026-02-02T00:00:00+00:00")]
    df = live_to_records(listings, snaps).set_index("record_id")
    assert df.loc["1|2026-01-01", "rent_twd_per_month"] == 9000.0


def test_live_timezone_edge():
    # UTC 2026-10-31 17:00 = 台北 2026-11-01 01:00 → 屬於 11 月
    listings = [_listing(1, "2026-10-31T17:00:00+00:00", "2026-10-31T17:30:00+00:00")]
    snaps = [
        _snap(1, 1, 15000, "2026-10-31T17:00:00+00:00"),
    ]
    df = live_to_records(listings, snaps)
    assert list(df["record_id"]) == ["1|2026-11-01"]

    # 月底判斷也用台北時間：台北 10/31 23:30 調價屬 10 月；
    # UTC 10/31 16:30 = 台北 11/1 00:30 屬 11 月
    listings = [_listing(2, "2026-10-01T00:00:00+00:00", "2026-11-05T00:00:00+00:00")]
    snaps = [
        _snap(1, 2, 20000, "2026-10-01T00:00:00+00:00"),
        _snap(2, 2, 21000, "2026-10-31T15:30:00+00:00"),  # 台北 10/31 23:30
        _snap(3, 2, 22000, "2026-10-31T16:30:00+00:00"),  # 台北 11/01 00:30
    ]
    df = live_to_records(listings, snaps).set_index("record_id")
    assert df.loc["2|2026-10-01", "rent_twd_per_month"] == 21000.0
    assert df.loc["2|2026-11-01", "rent_twd_per_month"] == 22000.0


def test_live_excludes_non_active_months():
    listings = [
        _listing(
            1,
            "2026-07-01T00:00:00+00:00",
            "2026-09-15T00:00:00+00:00",
            delisted="2026-09-15T00:00:00+00:00",
        )
    ]
    snaps = [
        _snap(1, 1, 18000, "2026-07-01T00:00:00+00:00"),
        _snap(2, 1, 18000, "2026-08-10T00:00:00+00:00", status="rented"),
        _snap(3, 1, 17000, "2026-09-01T00:00:00+00:00", status="active"),
    ]
    df = live_to_records(listings, snaps)
    assert sorted(df["record_id"]) == ["1|2026-07-01", "1|2026-09-01"]
    assert df.attrs["stats"]["dropped_month_non_active_by_status"] == {"rented": 1}


def test_live_missing_coords_and_no_snapshot():
    listings = [
        _listing(1, "2026-11-01T00:00:00+00:00", "2026-11-05T00:00:00+00:00", lat=None),
        _listing(2, "2026-11-01T00:00:00+00:00", "2026-11-05T00:00:00+00:00"),
    ]
    snaps = [_snap(1, 1, 10000, "2026-11-01T00:00:00+00:00")]
    df = live_to_records(listings, snaps)
    assert list(df["record_id"]) == ["1|2026-11-01"]
    assert df.iloc[0]["h3_r10"] is None
    stats = df.attrs["stats"]
    assert stats["missing_coords_listings"] == 1
    assert stats["missing_coords_rows"] == 1
    assert stats["dropped_listing_no_snapshot"] == 1
